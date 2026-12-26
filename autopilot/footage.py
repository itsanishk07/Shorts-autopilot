"""Free visuals: NASA Image and Video Library (public domain), Pexels, Pixabay."""
import os
import shutil
import random
import re
import subprocess
import time
from urllib.parse import quote

from . import llm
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
             params={"key": key, "q": query[:100], "per_page": 20, "safesearch": "true",
                     "video_type": "film"})
    if r.status_code != 200:
        log("Pixabay:", r.status_code, r.text[:200])
        return []
    out = []
    qwords = set(query.lower().split())
    keys = _keywords(query)
    for h in r.json().get("hits", []):
        tags = {t.strip().lower() for t in h.get("tags", "").split(",")}
        if (tags & BAD_TAGS) and not (qwords & BAD_TAGS):
            continue
        tagwords = set(re.findall(r"[a-z0-9]+", " ".join(tags)))
        if keys and not (keys & tagwords):      # Pixabay returns loosely related clips: insist on a match
            continue
        vids = h.get("videos", {})
        f = vids.get("large") or vids.get("medium") or {}
        if f.get("url") and (f.get("height") or 1080) >= 720:
            out.append({"url": f["url"], "credit": f'Pixabay / {h.get("user", "")}', "kind": "video",
                        "duration": h.get("duration", 5), "id": f"pixabay-{h['id']}",
                        "thumb": f.get("thumbnail") or (vids.get("medium") or {}).get("thumbnail")})
    return out


def pixabay_by_id(vid):
    """One Pixabay video by its id (free licence, no attribution required; credited anyway)."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return None
    r = http("GET", "https://pixabay.com/api/videos/", params={"key": key, "id": int(vid)})
    hits = r.json().get("hits", []) if r.status_code == 200 else []
    if not hits:
        log("Pixabay clip not found:", vid)
        return None
    h = hits[0]
    vids = h.get("videos", {})
    f = vids.get("large") if (vids.get("large") or {}).get("url") else vids.get("medium") or {}
    return {"url": f.get("url"), "credit": f'Pixabay / {h.get("user", "")}', "kind": "video",
            "duration": h.get("duration", 5), "id": f"pixabay-{h['id']}",
            "thumb": f.get("thumbnail")} if f.get("url") else None


STOP = {"the", "and", "with", "from", "into", "over", "view", "shot", "close", "closeup", "slow", "motion",
        "footage", "video", "image", "photo", "real", "of", "in", "on", "a", "an", "at", "to", "up"}


def _keywords(query):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in STOP} | \
           {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in STOP}


COMMONS_SKIP = ("logo", "map", "diagram", "chart", "screenshot", "poster", "cover", "signature", "flag",
                "coat of arms", "icon", "plot", "graph", "svg", "stamp", "film still", "trailer")
FREE_LICENSES = ("public domain", "pd", "cc0", "cc by", "cc-by")


def commons(query, per_page=6, loose=False):
    """Wikimedia Commons: free-licensed photos that match specific things (Kevlar weave, InSight's
    mole, a tardigrade). Only public domain, CC0, CC BY and CC BY-SA files are used; the author
    and licence go into the video description."""
    r = http("GET", "https://commons.wikimedia.org/w/api.php",
             headers={"User-Agent": "ShortsAutopilot/1.0 (open-source video bot)"},
             params={"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                     "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": 20, "prop": "imageinfo",
                     "iiprop": "url|size|extmetadata|mime", "iiurlwidth": 2200})
    if r.status_code != 200:
        log("Commons:", r.status_code)
        return []
    pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    keys, out = _keywords(query), []
    for p in pages:
        title = p.get("title", "").lower()
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = (meta.get("LicenseShortName", {}).get("value") or "").lower()
        desc = re.sub(r"<[^>]+>", " ", (meta.get("ImageDescription", {}).get("value") or "")).lower()
        if any(s in title for s in COMMONS_SKIP) or not lic.startswith(FREE_LICENSES) or "nc" in lic.split():
            continue
        if info.get("mime") not in ("image/jpeg", "image/png") or min(info.get("width", 0), info.get("height", 0)) < 1000:
            continue
        if keys and not (keys & set(re.findall(r"[a-z0-9]+", title + " " + desc[:300]))):
            continue
        artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value") or "unknown").strip()[:60]
        big = info.get("thumburl") or info["url"]
        out.append({"url": big, "thumb": re.sub(r"/\d+px-", "/400px-", big) if "px-" in big else big,
                    "kind": "image", "id": f"commons-{p['pageid']}",
                    "credit": f"Wikimedia Commons / {artist} ({meta.get('LicenseShortName', {}).get('value', '')})"})
        if len(out) >= per_page:
            break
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


def nasa(query, per_page=6, loose=False):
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
            need = min(2, len([w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]))
            if sc >= (1 if loose else max(1, need)):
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
            thumb = next((f for suf in ("~thumb.jpg", "~small.jpg", "~medium.jpg")
                          for f in files if f.endswith(suf)), None)
            if pick:
                fix = lambda u: u.replace("http://", "https://").replace(" ", "%20") if u else None  # noqa: E731
                out.append({"url": fix(pick), "thumb": fix(thumb), "credit": "NASA", "kind": media,
                            "id": f"nasa-{d.get('nasa_id', pick)}", "title": d.get("title", "")})
        if len(out) >= per_page:
            break
    return out


SOURCES = {"nasa": nasa, "commons": commons, "pexels": pexels, "pixabay": pixabay}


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


AI_STYLE = ("cinematic still, photorealistic, dramatic low-key lighting, deep shadows, rich detail, "
            "shot on 35mm anamorphic lens, subtle film grain, muted teal and warm amber palette, "
            "vertical 9:16 composition, no text, no letters, no watermark, no logo")


_last_ai = [0.0]
_ai_off = [False]   # set after a failure so one bad provider does not stall the whole run
AI_GAP = float(os.environ.get("AI_IMAGE_GAP_SECONDS") or 46)   # anonymous free tier: 1 image / 45 s


def _clean_secret(name, pattern=r"[A-Za-z0-9_\-]{20,}"):
    """Pasted secrets sometimes pick up a line break or the text around them: keep the longest
    token-like piece (letters, digits, - and _)."""
    import re
    parts = re.findall(pattern, os.environ.get(name) or "")
    return max(parts, key=len) if parts else ""


_CF_OUT = False


def cloudflare_image(prompt, path, seed):
    """Cloudflare Workers AI free allowance (10,000 neurons/day, roughly a few hundred images).
    Needs CF_ACCOUNT_ID and CF_API_TOKEN secrets (SETUP.md, optional step)."""
    acct, token = _clean_secret("CF_ACCOUNT_ID", r"\b[0-9a-f]{32}\b"), _clean_secret("CF_API_TOKEN")
    global _CF_OUT
    if not (acct and token) or _CF_OUT:
        return None
    model = os.environ.get("CF_IMAGE_MODEL") or "@cf/black-forest-labs/flux-1-schnell"
    try:
        r = http("POST", f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
                 headers={"Authorization": f"Bearer {token}"}, timeout=120, retries=2,
                 json={"prompt": f"{prompt}. {AI_STYLE}"[:2000], "steps": 8})
    except Exception as e:  # noqa: BLE001
        log("Cloudflare image failed:", e)
        return None
    if r.status_code != 200:
        log("Cloudflare image:", r.status_code, r.text[:200])
        if r.status_code == 429:   # daily free allowance used up: stop asking for the rest of this run
            _CF_OUT = True
        return None
    import base64
    img = (r.json().get("result") or {}).get("image")
    if not img:
        return None
    with open(path, "wb") as f:
        f.write(base64.b64decode(img))
    if _usable(path, "image"):
        llm.count_image()
        return {"path": path, "kind": "image", "id": f"ai-cf-{seed}", "credit": "AI-generated (Flux)"}
    return None


def ai_image(prompt, path, seed):
    c = cloudflare_image(prompt, path, seed)
    if c:
        return c
    return pollinations_image(prompt, path, seed)


def pollinations_image(prompt, path, seed):
    """Free text-to-image (Pollinations, Flux model). The anonymous tier allows one image every
    45 seconds, so requests are spaced out. A free POLLINATIONS_TOKEN (set AI_IMAGE_GAP_SECONDS
    lower) raises the limit."""
    if _ai_off[0] or os.environ.get("CF_ACCOUNT_ID"):
        return None
    url = "https://image.pollinations.ai/prompt/" + quote(f"{prompt}. {AI_STYLE}", safe="")
    headers = {}
    if os.environ.get("POLLINATIONS_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['POLLINATIONS_TOKEN']}"
    for attempt in range(3):
        wait = _last_ai[0] + AI_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_ai[0] = time.time()
        try:
            r = http("GET", url, headers=headers, timeout=90, retries=1,
                     params={"width": 1080, "height": 1920, "model": "flux", "nologo": "true",
                             "seed": seed, "private": "true"})
        except Exception as e:  # noqa: BLE001
            log("AI image failed:", e)
            r = None
        if r is not None and r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image"):
            with open(path, "wb") as f:
                f.write(r.content)
            if _usable(path, "image"):
                return {"path": path, "kind": "image", "id": f"ai-{seed}", "credit": "AI-generated (Flux)"}
            log("AI image came back as a small placeholder (free limit without a key); AI images off for this run")
            break
        elif r is not None:
            log("AI image:", r.status_code, r.headers.get("Content-Type"), r.text[:160])
            if r.status_code in (401, 403):
                break
    _ai_off[0] = True
    return None


def _thumb_bytes(c):
    """Small JPEG of a candidate for the picture editor."""
    try:
        r = http("GET", c.get("thumb") or c["url"], timeout=30, retries=1,
                 headers={"User-Agent": "ShortsAutopilot/1.0 (open-source video bot)"})
        if r.status_code != 200 or not r.headers.get("Content-Type", "").startswith("image"):
            return None
        from io import BytesIO
        from PIL import Image
        im = Image.open(BytesIO(r.content)).convert("RGB")
        im.thumbnail((512, 512))
        buf = BytesIO()
        im.save(buf, "JPEG", quality=80)
        return buf.getvalue()
    except Exception:  # noqa: BLE001
        return None


def fit_ok(c):
    return c.get("kind") == "image"


def _choose(cands, beat, limit, workdir, bi, seen, cfg, spares=None):
    """Let the picture editor rank candidates against the spoken line, then download the best.
    Approved pictures that don't fit in this beat go to `spares` for beats that found nothing."""
    stills = [c for c in cands if c.get("kind") == "image" or (c.get("kind") == "video" and c.get("thumb"))]
    # without the picture editor, stock video is never trusted (it was often off-topic)
    order = [c for c in cands if not c.get("id", "").startswith(("pixabay-", "pexels-"))]
    if cfg is not None and stills:
        thumbs, idx = [], []
        for i, c in enumerate(stills[:10]):
            b = _thumb_bytes(c)
            if b:
                thumbs.append(b)
                idx.append(i)
        fit = llm.pick_images(beat.get("text", ""), thumbs, cfg)
        if fit is not None:
            order = [stills[idx[i]] for i in fit]
            # moving footage first: real motion beats a slow zoom on a still
            order = [c for c in order if c.get("kind") == "video"] + [c for c in order if c.get("kind") != "video"]
            log(f"Picture editor: {len(order)}/{len(thumbs)} fit \"{beat.get('text', '')[:50]}\" "
                f"({sum(1 for c in order if c.get('kind') == 'video')} moving)")
    got = []
    for c in order:
        if len(got) >= limit:
            if spares is not None and c["id"] not in seen and fit_ok(c):
                spares.append(c)
            continue
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        ext = ".jpg" if c.get("kind") == "image" else ".mp4"
        path = os.path.join(workdir, f"b{bi:02d}_{len(got)}{ext}")
        if _download(c, path):
            c["path"] = path
            got.append(c)
    return got


def find_for_beats(beats, shots_per_beat, workdir, fallback_query, order=("nasa", "commons", "ai"), cfg=None):
    """For each beat, collect up to `shots_per_beat[i]` relevant visuals:
    real public-domain/free photos of the named thing first (NASA, Commons), then an AI-generated
    cinematic image of exactly what the line says, then (if enabled) tag-matched stock clips.
    Returns a list (one entry per beat) of lists of clip dicts with a local "path".
    Beats left empty get a branded title card in video.py."""
    real = [o for o in order if o in SOURCES]
    use_ai = "ai" in order
    seen, result, spares = set(), [], []
    for bi, beat in enumerate(beats):
        want = shots_per_beat[bi]
        got = []
        for k, f in enumerate(beat.get("files") or []):   # our own clips/pictures kept in the repo (assets/)
            if os.path.exists(f):
                ext = os.path.splitext(f)[1].lower()
                path = os.path.join(workdir, f"b{bi:02d}_own{k}{ext}")
                shutil.copy(f, path)
                got.append({"path": path, "kind": "video" if ext in (".mp4", ".mov", ".webm") else "image",
                            "id": "own-" + os.path.basename(f), "credit": "Cosmic Pocket (own artwork)"})
                log(f"Beat {bi + 1}: our own clip {f}")
            else:
                log("Own clip missing:", f)
        if got:   # the owner's own visuals fill the line; no AI stand-ins of a different ship
            result.append(got)
            continue
        for k, vid in enumerate(beat.get("clips") or []):   # exact moving clips picked by hand (Pixabay ids)
            c = pixabay_by_id(vid)
            path = os.path.join(workdir, f"b{bi:02d}_clip{k}.mp4")
            if c and c["id"] not in seen and _download(c, path):
                seen.add(c["id"])
                c["path"] = path
                got.append(c)
                log(f"Beat {bi + 1}: moving clip {c['id']}")
        if beat.get("real", True):
            limit = max(1, want - 1 if use_ai and beat.get("image_prompt") else want)
            cands = []
            for q in [beat.get("visual"), beat.get("backup")]:
                for name in real:
                    if not q or name in ("pixabay", "pexels") or len(cands) >= 8:
                        continue   # stock is a last resort, below
                    try:
                        hits = SOURCES[name](q)
                    except Exception as e:  # noqa: BLE001
                        log(f"{name} search failed: {e}")
                        hits = []
                    cands += [c for c in hits[:4] if c["id"] not in seen and c["id"] not in {x["id"] for x in cands}]
            for name in ("pixabay", "pexels"):     # moving footage, only if the picture editor approves it
                if name not in real or cfg is None or not beat.get("visual"):
                    continue
                try:
                    hits = SOURCES[name](beat["visual"])
                except Exception as e:  # noqa: BLE001
                    log(f"{name} search failed: {e}")
                    hits = []
                cands += [c for c in hits[:3] if c["id"] not in seen and c.get("thumb")]
            got += _choose(cands, beat, limit, workdir, bi, seen, cfg, spares)
        framings = ["", "Close-up detail of the same scene. "]
        k = 0
        while use_ai and beat.get("image_prompt") and len(got) < want and k < len(framings):
            c = ai_image(framings[k] + beat["image_prompt"], os.path.join(workdir, f"b{bi:02d}_ai{k}.jpg"),
                         1000 + bi * 7 + k)
            k += 1
            if not c:
                break
            got.append(c)
        if not got:
            # AI unavailable: a loosely related real image (e.g. "Mars surface", "nebula") still beats
            # an empty card or a random stock clip
            cands = []
            for q in [beat.get("backup"), beat.get("visual")]:
                for name in ("nasa", "commons"):
                    if not q or name not in real or len(cands) >= 8:
                        continue
                    try:
                        hits = SOURCES[name](q, loose=True)
                    except Exception as e:  # noqa: BLE001
                        log(f"{name} search failed: {e}")
                        hits = []
                    cands += [c for c in hits[:4] if c["id"] not in seen and c["id"] not in {x["id"] for x in cands}]
            got += _choose(cands, beat, 1, workdir, bi, seen, cfg)
        if not got and cfg is None:   # unvetted stock only when there is no picture editor at all
            for name in ("pixabay", "pexels"):
                if name not in real or got:
                    continue
                for c in SOURCES[name](beat.get("visual") or "")[:2]:
                    if c["id"] in seen:
                        continue
                    seen.add(c["id"])
                    path = os.path.join(workdir, f"b{bi:02d}_s.mp4")
                    if _download(c, path):
                        c["path"] = path
                        got.append(c)
                        break
        result.append(got)
    _fill_gaps(result, spares, workdir, seen)
    log(f"Footage: {sum(len(r) for r in result)} visuals for {len(beats)} beats "
        f"({sum(1 for r in result for c in r if c['id'].startswith('ai-'))} AI)")
    return result


def _fill_gaps(result, spares, workdir, seen):
    """Beats with no picture of their own (abstract lines like "NASA asked companies") get an
    on-topic picture the editor approved elsewhere, else a fresh crop of the nearest beat's picture,
    so the video never sits on a black title card for long."""
    reused = set()
    for bi, got in enumerate(result):
        if got:
            continue
        while spares and not got:
            c = spares.pop(0)
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            path = os.path.join(workdir, f"b{bi:02d}_spare.jpg")
            if _download(c, path):
                c["path"] = path
                c["filled"] = True
                got.append(c)
        if not got:
            near = sorted((abs(j - bi), j) for j, r in enumerate(result) if r and j != bi)
            for _, j in near:
                stills = [c for c in result[j] if c.get("kind") == "image" and not c.get("filled")
                          and c["id"] not in reused]
                if stills:
                    reused.add(stills[-1]["id"])   # each picture is borrowed at most once
                    got.append(dict(stills[-1], filled=True, id=stills[-1]["id"] + f"-r{bi}"))
                    break
        if got:
            log(f"Beat {bi + 1}: filled with an on-topic picture from elsewhere in the video")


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
