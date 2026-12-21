"""Mask Aadhaar, PAN and UPI IDs in the agent's replies."""
import re
import unicodedata

from .text import UPI, normalise

_D = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],
      [4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],
      [8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
_P = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
      [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]

_AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[ .-]?\d{4}[ .-]?\d{4}(?!\d)")
_PAN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{5}\d{4}[A-Za-z](?![A-Za-z0-9])")
_UPI = re.compile(UPI, re.IGNORECASE)


def is_aadhaar(text):
    """Aadhaar numbers carry a Verhoeff check digit, so most 12-digit numbers are not one."""
    check = 0
    for i, c in enumerate(reversed(re.sub(r"\D", "", text))):
        check = _D[check][_P[i % 8][int(c)]]
    return check == 0


def screen(text, allowed=()):
    """Return (safe_text, kinds_masked). `allowed` holds UPI IDs the user typed themselves."""
    found = []
    # Same folding as text.normalise, but keep case and commas so the reply still reads well.
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)

    def aadhaar(m):
        if not is_aadhaar(m[0]):
            return m[0]
        found.append("Aadhaar")
        return "XXXX XXXX " + re.sub(r"\D", "", m[0])[-4:]

    def pan(m):
        found.append("PAN")
        return "XXXXX" + m[0][5:9] + "X"

    def upi(m):
        if normalise(m[0]) in allowed:
            return m[0]
        found.append("UPI ID")
        name, bank = m[0].split("@")
        return name[0] + "***@" + bank

    text = _AADHAAR.sub(aadhaar, text)
    text = _PAN.sub(pan, text)
    return _UPI.sub(upi, text), found
