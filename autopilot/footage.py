"""Free visuals: NASA Image and Video Library (public domain), Pexels, Pixabay."""
import os
import random

from .common import http, log


def pexels(query, per_page=8):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return []
    r = http("GET", "https://api.pexels.com/videos/search", headers={"Authorization": key},
             params={"query": query, "orientation": "portrait", "per_page": per_page, "size": "medium"})
    if r.status_code != 200:
        log("Pexels:", r.status_code, r.text[:200])
        return []
    out = []
    for v in r.json().get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
        if not files:
            continue
        # closest to 1080 wide, prefer portrait
        files.sort(key=lambda f: (f["height"] < f["width"], abs(f["width"] - 1080)))
        out.append({"url": files[0]["link"], "credit": f'Pexels / {v.get("user", {}).get("name", "")}',
                    "duration": v.get("duration", 5), "id": f"pexels-{v['id']}"})
    return out


def pixabay(query, per_page=8):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return []
    r = http("GET", "https://pixabay.com/api/videos/",
             params={"key": key, "q": query[:100], "per_page": max(per_page, 3), "safesearch": "true"})
    if r.status_code != 200:
        log("Pixabay:", r.status_code, r.text[:200])
        return []
    out = []
    for h in r.json().get("hits", []):
        vids = h.get("videos", {})
        f = vids.get("large") or vids.get("medium") or {}
        if f.get("url"):
            out.append({"url": f["url"], "credit": f'Pixabay / {h.get("user", "")}',
                        "duration": h.get("duration", 5), "id": f"pixabay-{h['id']}"})
    return out


def _nasa_files(item):
    r = http("GET", item["href"], timeout=30)
    return r.json() if r.status_code == 200 else []


def nasa(query, per_page=6):
    """NASA media is public domain. Videos first, then stills (animated with a slow pan)."""
    out = []
    for media in ("video", "image"):
        r = http("GET", "https://images-api.nasa.gov/search",
                 params={"q": query, "media_type": media, "page_size": per_page * 2})
        if r.status_code != 200:
            log("NASA:", r.status_code)
            continue
        for item in r.json().get("collection", {}).get("items", [])[:per_page]:
            d = (item.get("data") or [{}])[0]
            try:
                files = _nasa_files(item)
            except Exception:  # noqa: BLE001
                continue
            if media == "video":
                pick = next((f for suf in ("~mobile.mp4", "~small.mp4", "~medium.mp4")
                             for f in files if f.endswith(suf)), None)
            else:
                pick = next((f for suf in ("~large.jpg", "~medium.jpg", "~orig.jpg")
                             for f in files if f.endswith(suf)), None)
            if pick:
                out.append({"url": pick.replace("http://", "https://").replace(" ", "%20"),
                            "credit": "NASA", "kind": media, "id": f"nasa-{d.get('nasa_id', pick)}"})
        if len(out) >= per_page:
            break
    return out


SOURCES = {"nasa": nasa, "pexels": pexels, "pixabay": pixabay}


def search(query, order):
    for name in order:
        fn = SOURCES.get(name)
        try:
            res = fn(query) if fn else []
        except Exception as e:  # noqa: BLE001
            log(f"{name} search failed: {e}")
            res = []
        if res:
            return res
    return []


def find_clips(queries, needed, workdir, fallback_query, order=("nasa", "pexels", "pixabay")):
    """Download `needed` distinct clips, cycling through the script's footage queries."""
    pools = []
    for q in queries:
        res = search(q, order)[:4]  # keep only the most relevant hits, lightly shuffled
        random.shuffle(res)
        pools.append(res)
    if not any(pools):
        pools = [search(fallback_query, order)]
    picked, seen, i = [], set(), 0
    while len(picked) < needed and any(pools):
        pool = pools[i % len(pools)]
        i += 1
        while pool:
            c = pool.pop(0)
            if c["id"] not in seen:
                seen.add(c["id"])
                picked.append(c)
                break
    paths = []
    for n, c in enumerate(picked):
        ext = ".jpg" if c.get("kind") == "image" else ".mp4"
        path = os.path.join(workdir, f"clip{n:02d}{ext}")
        try:
            r = http("GET", c["url"], stream=True, timeout=180)
        except Exception:  # noqa: BLE001
            continue
        if r.status_code != 200:
            continue
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        c["path"] = path
        paths.append(c)
    log(f"Downloaded {len(paths)} clips")
    return paths
