"""Free news headlines agent (no API keys, no paid services, no dependencies).

Fetches RSS/Atom feeds listed in feeds.json, dedupes stories, and writes a
daily Markdown digest to ./digests/. Optionally sends it to Telegram.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
CONFIG = json.loads((HERE / "feeds.json").read_text())
IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "Mozilla/5.0 (headlines-agent)"}


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed(xml_bytes: bytes):
    """Return [(title, link)] from an RSS 2.0 or Atom feed."""
    root = ET.fromstring(xml_bytes)
    items = []
    for el in root.iter():
        if local_name(el.tag) not in ("item", "entry"):
            continue
        title, link = "", ""
        for child in el:
            name = local_name(child.tag)
            if name == "title":
                title = (child.text or "").strip()
            elif name == "link":
                link = (child.text or "").strip() or child.attrib.get("href", "")
        if title and link:
            items.append((title, link))
    return items


def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def normalize(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def build_digest() -> str:
    per_feed = CONFIG.get("per_feed", 8)
    seen = set()
    now = datetime.now(IST)
    lines = [f"# Headlines - {now:%A, %d %B %Y}", ""]
    for category, feeds in CONFIG["categories"].items():
        section = []
        for feed in feeds:
            try:
                items = parse_feed(fetch(feed["url"]))
            except Exception as e:  # one bad feed must not kill the run
                print(f"WARN: {feed['name']} failed: {e}", file=sys.stderr)
                continue
            count = 0
            for title, link in items:
                key = normalize(title)
                if key in seen:
                    continue
                seen.add(key)
                section.append(f"- [{title}]({link}) _({feed['name']})_")
                count += 1
                if count >= per_feed:
                    break
        if section:
            lines += [f"## {category}", *section, ""]
    return "\n".join(lines).strip() + "\n"


def save(text: str) -> Path:
    out = HERE / "digests"
    out.mkdir(exist_ok=True)
    path = out / f"{datetime.now(IST):%Y-%m-%d}.md"
    path.write_text(text)
    return path


def send_telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return
    # Telegram caps messages at 4096 chars; split on line boundaries.
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > 3800:
            chunks.append(cur)
            cur = ""
        cur += line
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        data = urllib.parse.urlencode({
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": "true",
        }).encode()
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20
        )


def main() -> int:
    digest = build_digest()
    if "\n- [" not in digest:
        print("No headlines fetched from any feed", file=sys.stderr)
        return 1
    print(f"Saved {save(digest)}")
    send_telegram(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
