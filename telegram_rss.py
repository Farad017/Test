import os
import sys
import re
import json
import time
import html
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

MAX_MESSAGES_PER_RUN = 200
DELAY_SECONDS = 5
MAX_AGE_HOURS = 24


def fetch_feed_xml():
    url = (
        "https://raw.githubusercontent.com/Farad017/"
        "Naijanews/main/feed.xml?t=" + str(int(time.time()))
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def parse_items(xml_text):
    root = ET.fromstring(xml_text)
    items = []
    for item in root.findall(".//item"):
        title = item.findtext("title") or "Untitled"
        link = item.findtext("link") or ""
        desc = item.findtext("description") or ""
        pub = item.findtext("pubDate") or ""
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
        return None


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
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "link_preview_options": {"is_disabled": True},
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
                    retry_after = json.loads(body).get(
                        "parameters", {}
                    ).get("retry_after", 10)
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
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Missing TELEGRAM_TOKEN or CHAT_ID.")
        sys.exit(1)

    xml_text = fetch_feed_xml()
    items = parse_items(xml_text)
    items.reverse()

    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=MAX_AGE_HOURS)

    mem_file = "posted_links.json"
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
        title = re.sub(r"\s+", " ", item["title"]).strip()
        if not title:
            title = "Untitled"
        safe_title = html.escape(title, quote=False)
        safe_link = html.escape(link, quote=True)
        text = f'<a href="{safe_link}">{safe_title}</a>'

        print(f"Sending: {title[:60]}...")
        if send_telegram(token, chat_id, text):
            posted_set.add(link)
            posted_list.append(link)
            sent_count += 1
            save_posted(mem_file, posted_list)
            time.sleep(DELAY_SECONDS)
        else:
            print("Stopping due to send failure.")
            break

    save_posted(mem_file, posted_list)
    print(f"Broadcast complete. Sent {sent_count} message(s).")


if __name__ == "__main__":
    main()
