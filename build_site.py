"""Build the hosted demo: a static page that runs the gateway in the visitor's browser.

    python build_site.py <folder>
"""
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

from mudrika.browser import call

ROOT = Path(__file__).parent
FILES = [*sorted((ROOT / "mudrika").glob("*.py")),
         *(ROOT / "data" / n for n in ("scenarios.json", "hard_attacks.json", "recorded_answers.json"))]
SKIP = {"app.py", "mcp_adapter.py"}  # these need a server
POLICY = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'; "
          "connect-src 'self' https://cdn.jsdelivr.net")


def build(out):
    out = Path(out)
    shutil.copytree(ROOT / "web", out, dirs_exist_ok=True)
    (out / "demo").mkdir(exist_ok=True)
    (out / ".nojekyll").touch()
    page = (out / "index.html").read_text("utf-8")
    for old, new in (
        ('<meta charset="utf-8">', f'<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{POLICY}">'),
        ("</main>", '<footer>Online demo. The bank and every message are made up. The gateway runs inside your browser, '
                    'and real-AI answers are recorded. <a href="https://github.com/Ujjawal030206/mudrika">Code on GitHub</a></footer>\n</main>'),
        ('<script src="app.js">', '<script src="browser.js"></script>\n<script src="app.js">'),
    ):
        assert page.count(old) == 1, old
        page = page.replace(old, new)
    (out / "index.html").write_text(page, "utf-8")
    for name in ("scenarios", "results"):
        (out / "demo" / f"{name}.json").write_text(call(name), "utf-8")
    with zipfile.ZipFile(out / "demo/app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            if f.name not in SKIP:
                z.write(f, f.relative_to(ROOT).as_posix())
    # Browsers keep old copies, so every build asks for its files under new addresses.
    source = b"".join(f.read_bytes() for f in [*FILES, *sorted((ROOT / "web").iterdir()), *sorted((ROOT / "data").glob("results*.json"))])
    version = "?v=" + hashlib.sha256(source).hexdigest()[:10]
    for name, links in (("index.html", ('"style.css', '"browser.js', '"app.js')),
                        ("browser.js", ('"demo/app.zip', '".json'))):
        text = (out / name).read_text("utf-8")
        for link in links:
            assert text.count(link + '"') == 1, link
            text = text.replace(link + '"', link + version + '"')
        (out / name).write_text(text, "utf-8")
    print("Built", out, round(sum(f.stat().st_size for f in out.rglob("*") if f.is_file()) / 1024), "KB")


if __name__ == "__main__":
    build(sys.argv[1])
