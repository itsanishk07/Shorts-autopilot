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
    r = http("GET", f"https://www.reddit.com/r/{sub}/top/.rss?t=day&limit={limit}")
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
