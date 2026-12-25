import os
import sys
import re
import json
import time
import glob
import html
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

FEED_URL = "https://farad017.github.io/Naijanews/feed.xml"
MAX_MESSAGES_PER_RUN = 200
DELAY_SECONDS = 5          # delay between individual messages only
MAX_AGE_HOURS = 24         # ignore anything older than 24 hours


def fetch_feed_xml():
    if os.path.exists("feed.xml"):
        with open("feed.xml", "r", encoding="utf-8") as f:
            return f.read()
    req = urllib.request.Request(FEED_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def parse_items(xml_text):
    root = ET.fromstring(xml_text)
    items = []

    # RSS 2.0 <item>
    for item in root.findall(".//item"):
        title = item.findtext("title") or "Untitled"
        link = item.findtext("link") or ""
        desc = item.findtext("description") or ""
        pub = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or ""
        items.append({
            "title": html.unescape(title).strip(),
            "link": link.strip(),
            "summary": html.unescape(desc).strip(),
            "date_raw": pub.strip(),
        })

    # Atom fallback <entry>
    if not items:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns):
            title = entry.findtext("a:title", default="Untitled", namespaces=ns)
            link_el = entry.find("a:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""
            desc = entry.findtext("a:summary", default="", namespaces=ns)
            pub = entry.findtext("a:published", default="", namespaces=ns) or entry.findtext("a:updated", default="", namespaces=ns)
            items.append({
                "title": html.unescape(title).strip(),
                "link": link.strip(),
                "summary": html.unescape(desc).strip(),
                "date_raw": pub.strip(),
            })

    return items


def parse_date(raw):
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        raw_clean = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw_clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def find_memory_file():
    preferred = [
        "posted_links.json",
        "memory_bank.json",
        "sent_links.json",
        "posted.json",
        "state.json",
    ]
    for name in preferred:
        if os.path.exists(name):
            return name
    for jf in glob.glob("*.json"):
        if jf in ("package.json", "package-lock.json"):
            continue
        try:
            with open(jf, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, (list, dict)):
                return jf
        except Exception:
            continue
    return "posted_links.json"


def load_posted(filename):
    if not os.path.exists(filename):
        return set(), []
    try:
        with open(filename, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return set(data), data
        if isinstance(data, dict):
            for value in data.values():
                if isinstance(value, list):
                    return set(value), value
    except Exception:
        pass
    return set(), []


def save_posted(filename, posted_list):
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(posted_list, f, indent=2)


def send_telegram(token, chat_id, text):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": False,
    }
    data = json.dumps(payload).encode("utf-8")

    for _ in range(3):
        try:
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status == 200:
                    return True
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            if e.code == 429:
                try:
                    retry_after = json.loads(body).get("parameters", {}).get("retry_after", 10)
                except Exception:
                    retry_after = 10
                print(f"Rate limited. Sleeping {retry_after}s...")
                time.sleep(retry_after)
                continue
            print(f"Transmission failed ({e.code}): {body}")
            return False
        except Exception as e:
            print(f"Request error: {e}")
            time.sleep(5)
    return False


def main():
    # No night-hour / quiet-hours sleep or skip here: runs 24/7 at any hour.

    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Missing TELEGRAM_TOKEN or CHAT_ID.")
        sys.exit(1)

    xml_text = fetch_feed_xml()
    items = parse_items(xml_text)
    items.reverse()  # oldest first

    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=MAX_AGE_HOURS)

    mem_file = find_memory_file()
    posted_set, posted_list = load_posted(mem_file)
    print(f"Loaded {len(posted_list)} posted links from {mem_file}")

    eligible = []
    skipped_old = 0
    skipped_posted = 0

    for item in items:
        link = item["link"]
        if not link:
            continue

        dt = parse_date(item["date_raw"])
        if not dt or dt < cutoff:
            skipped_old += 1
            continue

        if link in posted_set:
            skipped_posted += 1
            continue

        eligible.append((dt, item, link))

    print(
        f"Recent unposted items (<{MAX_AGE_HOURS}h): {len(eligible)} "
        f"(skipped_old={skipped_old}, skipped_posted={skipped_posted})"
    )

    if not eligible:
        print("No new na1ra1and nodes detected. System idle.")
        return

    sent_count = 0
    for dt, item, link in eligible[:MAX_MESSAGES_PER_RUN]:
        title = item["title"]
        summary = re.sub(r"<[^>]+>", "", item["summary"]).strip()
        if len(summary) > 300:
            summary = summary[:300] + "..."

        text = f"{title}\n{link}"
        if summary:
            text += f"\n\n{summary}"

        print(f"Sending: {title[:60]}...")
        if send_telegram(token, chat_id, text):
            posted_set.add(link)
            posted_list.append(link)
            sent_count += 1
            save_posted(mem_file, posted_list)
            time.sleep(DELAY_SECONDS)   # 5s spacing between messages only
        else:
            print("Stopping due to send failure.")
            break

    save_posted(mem_file, posted_list)
    print(f"Broadcast complete. Sent {sent_count} message(s).")


if __name__ == "__main__":
    main()
