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
