"""Free visuals: NASA Image and Video Library (public domain), Pexels, Pixabay."""
import os
import random
import re
import subprocess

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


BAD_TAGS = {"cartoon", "animation", "animated", "illustration", "clipart", "clip art", "doodle", "emoji",
            "comic", "kids", "logo", "text", "intro", "background loop", "motion graphics", "particles",
            "abstract", "woman", "man", "girl", "boy", "people", "model", "portrait", "selfie"}


def pixabay(query, per_page=10):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return []
    r = http("GET", "https://pixabay.com/api/videos/",
             params={"key": key, "q": query[:100], "per_page": max(per_page, 3), "safesearch": "true",
                     "video_type": "film", "order": "popular"})
    if r.status_code != 200:
        log("Pixabay:", r.status_code, r.text[:200])
        return []
    out = []
    qwords = set(query.lower().split())
    for h in r.json().get("hits", []):
        tags = {t.strip().lower() for t in h.get("tags", "").split(",")}
        if (tags & BAD_TAGS) and not (qwords & BAD_TAGS):
            continue
        vids = h.get("videos", {})
        f = vids.get("large") or vids.get("medium") or {}
        if f.get("url") and (f.get("height") or 1080) >= 720:
            out.append({"url": f["url"], "credit": f'Pixabay / {h.get("user", "")}', "kind": "video",
                        "duration": h.get("duration", 5), "id": f"pixabay-{h['id']}"})
    return out


NASA_SKIP = ("briefing", "conference", "interview", "panel", "podium", "speaks", "remarks", "ceremony",
             "portrait", "headshot", "town hall", "webinar", "event", "meeting", "award", "visit",
             "tour", "q&a", "press", "lecture", "talk", "logo", "infographic", "poster", "graphic",
             "chart", "diagram", "update", "live", "media day", "students", "teacher")


def _nasa_files(item):
    r = http("GET", item["href"], timeout=30)
    return r.json() if r.status_code == 200 else []


def _score(query, d):
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    hay = " ".join([d.get("title", ""), " ".join(d.get("keywords", []) or []), d.get("description", "")[:400]]).lower()
    title = d.get("title", "").lower()
    return sum(2 if w in title else 1 for w in words if w in hay)


def nasa(query, per_page=6):
    """NASA media is public domain. Stills (animated with a smooth camera move) are usually far
    better than NASA's video library, which is full of briefings, so stills are ranked first."""
    out = []
    for media in ("image", "video"):
        r = http("GET", "https://images-api.nasa.gov/search",
                 params={"q": query, "media_type": media, "page_size": 40})
        if r.status_code != 200:
            log("NASA:", r.status_code)
            continue
        items = []
        for item in r.json().get("collection", {}).get("items", []):
            d = (item.get("data") or [{}])[0]
            text = (d.get("title", "") + " " + d.get("description", "")[:300]).lower()
            if any(s in text for s in NASA_SKIP):
                continue
            sc = _score(query, d)
            if sc > 0:
                items.append((sc, item, d))
        items.sort(key=lambda x: -x[0])
        for _, item, d in items[:per_page]:
            try:
                files = _nasa_files(item)
            except Exception:  # noqa: BLE001
                continue
            if media == "video":
                pick = next((f for suf in ("~orig.mp4", "~large.mp4", "~medium.mp4")
                             for f in files if f.endswith(suf)), None)
            else:
                pick = next((f for suf in ("~orig.jpg", "~orig.png", "~large.jpg", "~orig.tif")
                             for f in files if f.lower().endswith(suf)), None)
                if pick and pick.lower().endswith(".tif"):
                    pick = next((f for f in files if f.endswith("~large.jpg")), None)
            if pick:
                out.append({"url": pick.replace("http://", "https://").replace(" ", "%20"),
                            "credit": "NASA", "kind": media, "id": f"nasa-{d.get('nasa_id', pick)}",
                            "title": d.get("title", "")})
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


MAX_BYTES = {"image": 40e6, "video": 250e6}


def _download(c, path):
    try:
        r = http("GET", c["url"], stream=True, timeout=180)
    except Exception:  # noqa: BLE001
        return False
    if r.status_code != 200:
        return False
    limit = MAX_BYTES.get(c.get("kind", "video"), 250e6)
    if float(r.headers.get("Content-Length") or 0) > limit:
        r.close()
        return False
    got = 0
    with open(path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            got += len(chunk)
            if got > limit:
                break
            f.write(chunk)
    return got <= limit and _usable(path, c.get("kind"))


def _usable(path, kind):
    """Reject tiny or broken media: low-res footage is what made early videos look cheap."""
    try:
        if kind == "image":
            from PIL import Image
            with Image.open(path) as im:
                return min(im.size) >= 800
        out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                       "stream=width,height", "-of", "csv=p=0", path], text=True)
        w, h = (int(x) for x in out.strip().split(",")[:2])
        return min(w, h) >= 700
    except Exception:  # noqa: BLE001
        return False


def find_for_beats(beats, shots_per_beat, workdir, fallback_query, order=("nasa", "pixabay", "pexels")):
    """For each beat, download up to `shots_per_beat[i]` distinct, relevant clips.
    Returns a list (one entry per beat) of lists of clip dicts with a local "path"."""
    seen, result = set(), []
    for bi, beat in enumerate(beats):
        want = shots_per_beat[bi]
        got = []
        for q in [beat.get("visual"), beat.get("backup")]:
            if not q or len(got) >= want:
                continue
            for c in search(q, order)[: want + 4]:
                if len(got) >= want:
                    break
                if c["id"] in seen:
                    continue
                seen.add(c["id"])
                ext = ".jpg" if c.get("kind") == "image" else ".mp4"
                path = os.path.join(workdir, f"b{bi:02d}_{len(got)}{ext}")
                if _download(c, path):
                    c["path"] = path
                    got.append(c)
        result.append(got)
    # beats with nothing borrow from a neighbour (shown with a different camera move)
    if not any(result):
        fb = []
        for c in search(fallback_query, order)[:6]:
            path = os.path.join(workdir, f"fb_{len(fb)}{'.jpg' if c.get('kind') == 'image' else '.mp4'}")
            if _download(c, path):
                c["path"] = path
                fb.append(c)
        result = [fb[:] for _ in beats]
    for bi in range(len(result)):
        if not result[bi]:
            for d in range(1, len(result)):
                for j in (bi - d, bi + d):
                    if 0 <= j < len(result) and result[j] and not result[bi]:
                        result[bi] = result[j][-1:]
    log(f"Footage: {sum(len(r) for r in result)} clips for {len(beats)} beats")
    return result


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
