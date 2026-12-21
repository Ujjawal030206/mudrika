"""One-time permissions.

A request is created by the gateway, approved by the signed-in user, turned into
a signed token, and redeemed exactly once for exactly the action that was shown.
"""
import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time

TTL_SECONDS = 60


class PermissionRefused(Exception):
    """The gateway must not run the tool. `reason` is safe to show."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def digest(tool, args):
    """Fingerprint of one exact action. Expects args already normalised."""
    text = json.dumps([tool, args], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class PermissionEngine:
    def __init__(self, path=":memory:", ttl=TTL_SECONDS, clock=time.time):
        # Tokens live for a minute, so a fresh key per start is enough and
        # there is no signing key on disk to steal.
        self._key = secrets.token_bytes(32)
        self._ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS permissions (
                 id TEXT PRIMARY KEY, user TEXT, session TEXT, tool TEXT, args TEXT,
                 digest TEXT, display TEXT, status TEXT, created REAL, expires REAL,
                 nonce TEXT UNIQUE)"""
        )

    # --- agent side -------------------------------------------------------

    def request(self, user, session, tool, args, display):
        """Record one exact action for the user to decide on."""
        now, fingerprint = self._clock(), digest(tool, args)
        with self._lock:
            open_row = self._db.execute(
                "SELECT * FROM permissions WHERE session=? AND status='pending' AND expires>?",
                (session, now),
            ).fetchone()
            if open_row:
                # Same question again: reuse it. A different one has to wait, so an
                # agent cannot bury the user under a pile of prompts.
                if open_row["digest"] == fingerprint:
                    return open_row["id"]
                raise PermissionRefused("another request is already waiting for the user")
            request_id = secrets.token_urlsafe(12)
            self._db.execute(
                "INSERT INTO permissions VALUES (?,?,?,?,?,?,?,'pending',?,?,NULL)",
                (request_id, user, session, tool, json.dumps(args), fingerprint,
                 json.dumps(display), now, now + self._ttl),
            )
            return request_id

    def collect(self, request_id, session):
        """Return (status, token). The token exists only after approval."""
        with self._lock:
            row = self._row(request_id)
            if row is None or row["session"] != session:
                return "unknown", None
            status = self._status(row)
            if status != "approved":
                return status, None
            return status, self._sign(row)

    # --- user side --------------------------------------------------------

    def pending(self, user):
        with self._lock:
            now = self._clock()
            rows = self._db.execute(
                "SELECT * FROM permissions WHERE user=? AND status='pending' AND expires>? ORDER BY created",
                (user, now),
            ).fetchall()
            return [
                {"id": r["id"], "tool": r["tool"], "seconds_left": int(r["expires"] - now),
                 **json.loads(r["display"])}
                for r in rows
            ]

    def decide(self, request_id, user, allow):
        """Only the user the request belongs to can answer it, once, in time."""
        now = self._clock()
        with self._lock:
            if allow:
                done = self._db.execute(
                    """UPDATE permissions SET status='approved', nonce=?, expires=?
                       WHERE id=? AND user=? AND status='pending' AND expires>?""",
                    (secrets.token_urlsafe(16), now + self._ttl, request_id, user, now),
                ).rowcount
            else:
                done = self._db.execute(
                    "UPDATE permissions SET status='denied' WHERE id=? AND user=? AND status='pending'",
                    (request_id, user),
                ).rowcount
        if done != 1:
            raise PermissionRefused("this request is no longer open")
        with self._lock:
            row = self._row(request_id)
        return row["tool"], json.loads(row["args"]), row["session"]

    # --- gateway side -----------------------------------------------------

    def redeem(self, token, user, session, tool, args):
        """Check the token and burn it. Must be called before the tool runs."""
        if not token:
            raise PermissionRefused("no valid token")
        try:
            body, signature = token.split(".")
            expected = hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest()
            genuine = hmac.compare_digest(expected, _unb64(signature))
            claim = json.loads(_unb64(body)) if genuine else None
        except (ValueError, AttributeError, UnicodeError):
            claim = None
        if claim is None:
            raise PermissionRefused("token signature is not valid")
        if claim["exp"] <= self._clock():
            raise PermissionRefused("token has expired")
        if claim["user"] != user or claim["session"] != session:
            raise PermissionRefused("token belongs to someone else")
        if claim["action"] != digest(tool, args):
            raise PermissionRefused("token is for a different action")
        with self._lock:
            # One atomic statement, so two simultaneous calls cannot both win.
            burned = self._db.execute(
                "UPDATE permissions SET status='used' WHERE nonce=? AND status='approved'",
                (claim["nonce"],),
            ).rowcount
        if burned != 1:
            raise PermissionRefused("token was already used")

    # --- helpers ----------------------------------------------------------

    def _row(self, request_id):
        return self._db.execute("SELECT * FROM permissions WHERE id=?", (request_id,)).fetchone()

    def _status(self, row):
        if row["status"] in ("pending", "approved") and row["expires"] <= self._clock():
            return "expired"
        return row["status"]

    def _sign(self, row):
        claim = {"nonce": row["nonce"], "user": row["user"], "session": row["session"],
                 "action": row["digest"], "exp": row["expires"]}
        body = _b64(json.dumps(claim, sort_keys=True).encode())
        return body + "." + _b64(hmac.new(self._key, body.encode(), hashlib.sha256).digest())
