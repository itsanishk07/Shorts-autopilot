"""Collect what is trending today from free sources."""
import os
import xml.etree.ElementTree as ET

from .common import http, log


def google_trends(geo, limit):
    r = http("GET", f"https://trends.google.com/trending/rss?geo={geo}")
    if r.status_code != 200:
        log(f"Google Trends {geo}: HTTP {r.status_code}")
        return []
    ns = {"ht": "https://trends.google.com/trending/rss"}
    out = []
    for item in ET.fromstring(r.content).iter("item"):
        title = item.findtext("title") or ""
        traffic = item.findtext("ht:approx_traffic", default="", namespaces=ns)
        news = [n.findtext("ht:news_item_title", default="", namespaces=ns)
                for n in item.findall("ht:news_item", ns)][:2]
        out.append({"source": f"google_trends_{geo}", "title": title,
                    "signal": traffic, "context": " | ".join(x for x in news if x)})
    return out[:limit]


def reddit(sub, limit):
    # Reddit often refuses cloud runners (403/404/429); fail fast instead of retrying
    r = http("GET", f"https://www.reddit.com/r/{sub}/top/.rss?t=day&limit={limit}", retries=1,
             headers={"User-Agent": "Mozilla/5.0 (compatible; ShortsAutopilot/1.0)"})
    if r.status_code != 200:
        log(f"Reddit r/{sub}: HTTP {r.status_code}")
        return []
    atom = "{http://www.w3.org/2005/Atom}"
    out = []
    for e in ET.fromstring(r.content).iter(f"{atom}entry"):
        out.append({"source": f"reddit_{sub}", "title": e.findtext(f"{atom}title") or "",
                    "signal": "top today", "context": ""})
    return out[:limit]


def youtube_popular(region, category, limit):
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        return []
    params = {"part": "snippet,statistics", "chart": "mostPopular", "regionCode": region,
              "maxResults": min(limit, 50), "key": key}
    if category and category != "0":
        params["videoCategoryId"] = category
    r = http("GET", "https://www.googleapis.com/youtube/v3/videos", params=params)
    if r.status_code != 200:
        log("YouTube popular:", r.status_code, r.text[:200])
        return []
    return [{"source": f"youtube_trending_{region}", "title": v["snippet"]["title"],
             "signal": f'{v["statistics"].get("viewCount", "?")} views',
             "context": ", ".join(v["snippet"].get("tags", [])[:5])}
            for v in r.json().get("items", [])]


def youtube_search(keyword, limit):
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        return []
    from datetime import datetime, timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"part": "snippet", "q": keyword, "type": "video", "videoDuration": "short",
              "order": "viewCount", "publishedAfter": since, "maxResults": min(limit, 25), "key": key}
    r = http("GET", "https://www.googleapis.com/youtube/v3/search", params=params)
    if r.status_code != 200:
        log("YouTube search:", r.status_code, r.text[:200])
        return []
    return [{"source": f"youtube_search:{keyword}", "title": i["snippet"]["title"],
             "signal": "top short, last 3 days", "context": ""} for i in r.json().get("items", [])]


def google_news(query, limit):
    """Google News RSS search: free, no key, works from GitHub runners."""
    r = http("GET", "https://news.google.com/rss/search",
             params={"q": f"{query} when:2d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    if r.status_code != 200:
        log(f"Google News '{query}': HTTP {r.status_code}")
        return []
    out = []
    for item in ET.fromstring(r.content).iter("item"):
        out.append({"source": f"news:{query}", "title": item.findtext("title") or "",
                    "signal": "in the news, last 2 days", "context": item.findtext("source") or ""})
    return out[:limit]


SKIP_WIKI = ("Main_Page", "Special:", "Wikipedia:", "File:", "Portal:", "Help:", "Talk:", "Category:")


def wikipedia_top(limit):
    """What the world is reading on Wikipedia yesterday: catches films, shows, games and
    space events that are spiking right now. Free, no key."""
    from datetime import datetime, timedelta, timezone
    for back in (1, 2):   # yesterday's list appears a few hours after midnight UTC
        d = datetime.now(timezone.utc) - timedelta(days=back)
        r = http("GET", f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/"
                        f"{d:%Y/%m/%d}", headers={"User-Agent": "ShortsAutopilot/1.0 (open-source video bot)"},
                 retries=1)
        if r.status_code == 200:
            break
    if r.status_code != 200:
        log("Wikipedia top:", r.status_code)
        return []
    arts = (r.json().get("items") or [{}])[0].get("articles", [])
    out = []
    for a in arts:
        if a["article"].startswith(SKIP_WIKI) or a["article"] in ("-", "Deaths_in_2026", "Deaths_in_2027"):
            continue
        out.append({"source": "wikipedia_most_read", "title": a["article"].replace("_", " "),
                    "signal": f"{a['views']:,} views yesterday", "context": ""})
    return out[:limit]


def steam_top(limit):
    """Steam's top sellers and new releases right now (public store API, no key)."""
    r = http("GET", "https://store.steampowered.com/api/featuredcategories", params={"cc": "us", "l": "english"})
    if r.status_code != 200:
        log("Steam:", r.status_code)
        return []
    data, out = r.json(), []
    for key, label in (("top_sellers", "Steam top seller"), ("new_releases", "Steam new release")):
        for g in (data.get(key) or {}).get("items", [])[:limit]:
            if g.get("name"):
                out.append({"source": "steam", "title": g["name"], "signal": label, "context": ""})
    return out[: limit * 2]


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001  one dead source must not stop the run
        log(f"{fn.__name__}{a[:1]} failed: {e}")
        return []


def collect(cfg):
    t = cfg["trends"]
    n = t.get("max_items_per_source", 15)
    items = []
    for geo in t.get("google_trends_geo", []):
        items += _safe(google_trends, geo, n)
    for sub in t.get("subreddits", []):
        items += _safe(reddit, sub, n)
    for q in t.get("news_queries", []):
        items += _safe(google_news, q, n)
    if t.get("wikipedia_top", True):
        items += _safe(wikipedia_top, 60)
    if t.get("steam", True):
        items += _safe(steam_top, n)
    items += _safe(youtube_popular, t.get("youtube_region", "US"), str(t.get("youtube_category_id", "0")), n)
    for kw in t.get("niche_search_keywords", []):
        items += _safe(youtube_search, kw, n)
    log(f"Collected {len(items)} trend items")
    return items


def report_markdown(items, picks=None):
    lines = ["# Daily trend report", ""]
    if picks:
        lines += ["## Picked for today", ""]
        for p in picks:
            lines.append(f"- **{p['title']}** ({p.get('trend_reason', '')})")
        lines.append("")
    by_src = {}
    for i in items:
        by_src.setdefault(i["source"], []).append(i)
    for src, rows in by_src.items():
        lines += [f"## {src}", ""]
        for r in rows:
            extra = f" ({r['signal']})" if r.get("signal") else ""
            lines.append(f"- {r['title']}{extra}")
        lines.append("")
    return "\n".join(lines)
