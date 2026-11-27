"""Download the four Valetax help pages and store cleaned text snapshots in kb/pages/.

The snapshots are committed so the project is reproducible offline. Re-run to refresh.
Usage: python scripts/fetch_kb.py
"""
import html
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

PAGES = {
    "how-to-deposit": "https://valetax.com/how-to-deposit/",
    "how-to-withdraw": "https://valetax.com/how-to-withdraw/",
    "how-to-open-an-account": "https://valetax.com/how-to-open-an-account/",
    "how-to-verify-account": "https://valetax.com/how-to-verify-account/",
}
OUT = Path(__file__).resolve().parent.parent / "kb" / "pages"
CUT_MARKER = "Important Access Notice"  # jurisdiction boilerplate, not support content


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", "", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|br)>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", "", raw)
    raw = html.unescape(raw)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
    lines = [ln for ln in lines if ln and ln != "-->"]
    text = "\n".join(lines)
    if CUT_MARKER in text:
        text = text.split(CUT_MARKER)[0].rstrip()
    return text


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for slug, url in PAGES.items():
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        text = html_to_text(body)
        header = "source: %s\nfetched: %s\n---\n" % (url, date.today().isoformat())
        (OUT / (slug + ".txt")).write_text(header + text + "\n", encoding="utf-8")
        print("saved", slug, len(text), "chars")
    return 0


if __name__ == "__main__":
    sys.exit(main())
