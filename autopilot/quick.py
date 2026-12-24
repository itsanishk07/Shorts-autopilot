"""Quick posts: one striking public-domain space image, a yellow circle on the key detail with a
zoomed inset, a bold one-sentence headline, and upbeat music. No voice-over. About 9 seconds."""
import base64
import json
import os
import re
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import footage, llm, sound
from .common import http, log

W, H, FPS = 1080, 1920, 30
YELLOW = (242, 196, 48)

# Sample stories: true, checkable facts with NASA pictures. The daily run will have Claude pick
# these from the news and the owner's idea bank instead.
SAMPLES = [
    {"nasa_id": "PIA23645", "query": "Pale Blue Dot Voyager Earth",
     "detail": "the tiny pale blue dot (Earth) inside a light beam",
     "headline": "That tiny dot is Earth, photographed by Voyager 1 from about 6 billion kilometres "
                 "away. Everyone you know is on it.",
     "source": "NASA/JPL-Caltech (Voyager 1, 1990; reprocessed 2020)"},
    {"nasa_id": "PIA17171", "query": "Day the Earth Smiled Cassini Saturn Earth",
     "detail": "the small bright dot of Earth below Saturn's rings, at the lower right",
     "headline": "That bright speck under Saturn's rings is Earth, seen by Cassini from 1.4 billion "
                 "kilometres away.",
     "source": "NASA/JPL-Caltech/Space Science Institute (Cassini, 2013)"},
    {"nasa_id": "PIA18274", "query": "Saturn hexagon north pole Cassini",
     "detail": "the hexagon-shaped jet stream around Saturn's north pole",
     "headline": "Saturn's north pole has a six-sided storm wider than two Earths, and it has been "
                 "spinning for over 40 years.",
     "source": "NASA/JPL-Caltech/Space Science Institute (Cassini)"},
]


def _font(size):
    for q in ("Inter Display:style=Black", "Inter:style=Black", "Inter:style=ExtraBold", "Inter:style=Bold",
              "DejaVu Sans:style=Bold"):
        try:
            path = subprocess.run(["fc-match", "-f", "%{file}", q], capture_output=True, text=True).stdout.strip()
            if path:
                return ImageFont.truetype(path, size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


def pick_and_locate(story, cfg, cands):
    """Haiku looks at the candidate pictures, picks the most striking one that really shows the
    subject, and gives the detail's position (fractions of width and height) and radius."""
    thumbs = [footage._thumb_bytes(c) for c in cands]
    keep = [(c, t) for c, t in zip(cands, thumbs) if t]
    if not keep:
        return None
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return {"cand": keep[0][0], "x": 0.5, "y": 0.45, "r": 0.12}
    import anthropic
    content = []
    for i, (_, b) in enumerate(keep):
        content += [{"type": "text", "text": f"Image {i}:"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.standard_b64encode(b).decode()}}]
    content.append({"type": "text", "text": (
        f'A space page will post one picture with this headline: "{story["headline"]}". '
        f'We will draw a small circle around {story["detail"]} and show a zoomed-in copy beside it, '
        "so the best picture is a wide, striking, real photo (no charts, text, logos, artist "
        "diagrams, people) where that detail is clearly visible but takes up only a small part of "
        "the frame (radius about 0.05 to 0.15 of the width). Reject collages, side-by-side panels, "
        "pictures with text labels, captions, borders or watermarks, and blurry or dull shots: if "
        "no image passes, return pick -1. Otherwise give the centre "
        "of that detail as fractions of the image width (x) and height (y), and a radius r as a "
        "fraction of the image width that just encloses it. "
        'Return only JSON: {"pick": index, "x": 0-1, "y": 0-1, "r": 0.03-0.3}')})
    client = anthropic.Anthropic()
    vmodel = cfg["llm"].get("vision_model", "claude-haiku-5-5")
    msg = client.messages.create(model=vmodel, max_tokens=2000, output_config={"effort": "low"},
                                 messages=[{"role": "user", "content": content}])
    llm.record_usage(vmodel, msg.usage)
    d = llm.parse_json("".join(b.text for b in msg.content if b.type == "text"))
    i = int(d.get("pick", 0))
    if i < 0 or i >= len(keep):
        return None
    return {"cand": keep[i][0], "x": float(d.get("x", 0.5)), "y": float(d.get("y", 0.45)),
            "r": max(0.03, min(0.3, float(d.get("r", 0.1)))), "rest": [c for j, (c, _) in enumerate(keep) if j != i]}


def energetic_track(path, seconds, seed=0, bpm=122):
    """Original upbeat electronic loop (our own, so no copyright claims): four-on-the-floor kick,
    off-beat hats, a driving bass line and a bright chord stab."""
    SR = sound.SR
    rng = np.random.default_rng(seed)
    n = int(SR * (seconds + 0.5))
    t = np.arange(n) / SR
    beat = 60 / bpm
    root = float(rng.choice([55.0, 58.27, 61.74]))           # A1, A#1, B1
    prog = [[0, 3, 7], [-4, 0, 3], [-2, 2, 5], [-5, -2, 2]]   # i - VI - VII - v
    mix = np.zeros(n)
    # kick
    kl = int(SR * 0.35)
    kt = np.arange(kl) / SR
    kick = np.sin(2 * np.pi * np.cumsum(48 + 110 * np.exp(-kt * 38)) / SR) * np.exp(-kt * 10)
    # hat: high-passed noise burst
    hl = int(SR * 0.06)
    hat = np.diff(rng.standard_normal(hl + 1)) * np.exp(-np.arange(hl) / SR * 60) * 0.18
    # clap on 2 and 4
    cl = int(SR * 0.18)
    clap = rng.standard_normal(cl) * np.exp(-np.arange(cl) / SR * 22) * 0.22
    steps = int(seconds / (beat / 2)) + 2
    for s in range(steps):
        at = int(s * beat / 2 * SR)
        if at >= n:
            break
        bar_pos = s % 8
        if s % 2 == 0 and s >= 2:                 # kick from the second beat (tiny lift-off)
            e = min(n, at + kl); mix[at:e] += kick[:e - at]
        if s % 2 == 1:
            e = min(n, at + hl); mix[at:e] += hat[:e - at]
        if bar_pos in (2, 6) and s >= 4:
            e = min(n, at + cl); mix[at:e] += clap[:e - at]
    # bass: 8th notes, saw through a soft low-pass
    bass = np.zeros(n)
    for s in range(steps):
        at = int(s * beat / 2 * SR)
        if at >= n:
            break
        chord = prog[(s // 8) % len(prog)]
        f = root * 2 ** (chord[0] / 12) * (2 if s % 4 == 3 else 1)
        ln = min(n - at, int(SR * beat / 2 * 0.9))
        tt = np.arange(ln) / SR
        saw = 2 * ((f * tt) % 1) - 1
        bass[at:at + ln] += saw * np.exp(-tt * 6) * 0.5
    a = 0.12
    for i in range(1, n):                         # one-pole low-pass
        bass[i] = bass[i - 1] + a * (bass[i] - bass[i - 1])
    mix += bass * 1.6
    # chord stabs on the off-beat of each beat, two octaves up, with a short tail
    stab = np.zeros(n)
    for s in range(steps):
        if s % 2 == 0:
            continue
        at = int(s * beat / 2 * SR)
        if at >= n:
            break
        chord = prog[(s // 8) % len(prog)]
        ln = min(n - at, int(SR * 0.25))
        tt = np.arange(ln) / SR
        tone = sum(np.sin(2 * np.pi * root * 4 * 2 ** (c / 12) * tt) +
                   0.4 * np.sin(2 * np.pi * root * 8 * 2 ** (c / 12) * tt) for c in chord)
        stab[at:at + ln] += tone * np.exp(-tt * 14) * 0.09
    mix += stab
    # riser over the first beat for the hook
    rl = int(SR * beat * 2)
    rt = np.arange(rl) / SR
    mix[:rl] += rng.standard_normal(rl) * (rt / rt[-1]) ** 2 * 0.06
    mix = np.tanh(mix * 1.4)
    mix *= np.minimum(1, (seconds + 0.5 - t) / 0.6).clip(0, 1)   # fade out
    mix /= np.max(np.abs(mix)) + 1e-9
    d = int(SR * 0.008)
    sound._write(path, np.stack([mix, np.concatenate([np.zeros(d), mix[:-d]])], axis=1) * 0.8)
    return path


def _wrap(draw, text, font, width):
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _ring(size, ring_w, fill_img=None):
    """Circle of diameter `size`: optional image inside, yellow ring, soft shadow. RGBA."""
    pad = 24
    im = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
    if fill_img is not None:
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        im.paste(fill_img.resize((size, size), Image.LANCZOS), (pad, pad), mask)
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((pad, pad + 6, pad + size, pad + size + 6), fill=(0, 0, 0, 150))
        sh = sh.filter(ImageFilter.GaussianBlur(12))
        im = Image.alpha_composite(sh, im)
    ImageDraw.Draw(im).ellipse((pad, pad, pad + size - 1, pad + size - 1), outline=YELLOW + (255,), width=ring_w)
    return im


def _pop(t, start, dur=0.28):
    """Scale for a quick overshoot pop-in; 0 before start."""
    if t < start:
        return 0.0
    x = (t - start) / dur
    if x >= 1:
        return 1.0
    return 0.6 + 0.4 * x + 0.15 * np.sin(np.pi * x)


def render(img_path, focus, headline, out_path, workdir, seconds=9.0, seed=0):
    src = Image.open(img_path).convert("RGB")
    sw, sh = src.size
    fx, fy = focus["x"] * sw, focus["y"] * sh
    fr = focus["r"] * sw
    # cover-crop to 9:16 around the detail, at 1.10x output size so we can push in
    Z = 1.10
    cw, ch = int(W * Z), int(H * Z)
    scale = max(cw / sw, ch / sh)
    big = src.resize((int(sw * scale) + 1, int(sh * scale) + 1), Image.LANCZOS)
    bx = int(min(max(fx * scale - cw / 2, 0), big.width - cw))
    by = int(min(max(fy * scale - ch * 0.42, 0), big.height - ch))   # detail sits a little above centre
    base = big.crop((bx, by, bx + cw, by + ch))
    px, py, pr = fx * scale - bx, fy * scale - by, min(max(fr * scale, 60), 170)   # detail in `base` px, ring kept small
    # inset: the detail zoomed ~3x, in a big circle on the opposite side
    inset_d = 470
    zoom_src = min(pr * 1.05, inset_d / 2 / 2.4)   # at least ~2.4x magnification in the inset
    crop = src.crop((int(fx - zoom_src / scale), int(fy - zoom_src / scale),
                     int(fx + zoom_src / scale), int(fy + zoom_src / scale)))
    inset = _ring(inset_d, 9, crop)
    # bottom shade + headline (static layer)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = np.zeros((H, W, 4), np.uint8)
    ramp = np.clip((np.arange(H) - H * 0.52) / (H * 0.30), 0, 1) ** 1.3 * 215
    g[..., 3] = ramp[:, None].astype(np.uint8)
    shade = Image.fromarray(g, "RGBA")
    d = ImageDraw.Draw(shade)
    size = 84
    font = _font(size)
    lines = _wrap(d, headline, font, W - 110)
    while len(lines) > 5 and size > 60:
        size -= 4
        font = _font(size)
        lines = _wrap(d, headline, font, W - 110)
    lh = int(size * 1.04)
    y0 = H - 330 - lh * len(lines)
    for i, ln in enumerate(lines):
        d.text((54, y0 + i * lh), ln, font=font, fill=(255, 255, 255, 255),
               stroke_width=0, spacing=0)
    base_np = np.asarray(base)
    frames = int(seconds * FPS)
    audio = os.path.join(workdir, "quick-music.wav")
    energetic_track(audio, seconds, seed=seed)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-i", audio, "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    ipos = None
    for k in range(frames):
        t = k / FPS
        z = 1.0 + 0.07 * (t / seconds)  # slow one-way push-in toward the detail
        vw, vh = cw / z, ch / z
        ox = min(max(px - vw * (px / cw), 0), cw - vw)
        oy = min(max(py - vh * (py / ch), 0), ch - vh)
        fr_img = Image.fromarray(base_np[int(oy):int(oy + vh), int(ox):int(ox + vw)]).resize((W, H), Image.BILINEAR)
        s_scr = W / vw
        cx, cy, cr = (px - ox) * s_scr, (py - oy) * s_scr, pr * s_scr
        frame = fr_img.convert("RGBA")
        a = _pop(t, 0.5)
        if a > 0:
            dia = int(cr * 2 * 1.25 * a)
            ring = _ring(max(dia, 40), 6)
            frame.alpha_composite(ring, (int(cx - ring.width / 2), int(cy - ring.height / 2)))
        b = _pop(t, 1.1)
        if b > 0:
            if ipos is None:   # choose once: the free corner farthest from the circle, clear of the text
                best = None
                for ix in (40, W - 40 - inset_d):
                    for iy in (200, int((200 + y0 - 40 - inset_d) / 2), y0 - 40 - inset_d):
                        mx, my = ix + inset_d / 2, iy + inset_d / 2
                        gap = np.hypot(mx - cx, my - cy) - inset_d / 2 - cr * 1.25
                        if best is None or gap > best[0]:
                            best = (gap, ix, iy)
                ipos = best[1:]
            ix, iy = ipos
            im = inset if b == 1.0 else inset.resize((int(inset.width * b), int(inset.height * b)))
            frame.alpha_composite(im, (int(ix + inset_d / 2 + 24 - im.width / 2), int(iy + inset_d / 2 + 24 - im.height / 2)))
        frame.alpha_composite(shade)
        p.stdin.write(np.asarray(frame.convert("RGB")).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    return out_path


def _nasa_asset(nasa_id):
    r = http("GET", f"https://images-api.nasa.gov/asset/{nasa_id}", timeout=30)
    if r.status_code != 200:
        log("NASA asset", nasa_id, r.status_code)
        return []
    files = [i.get("href", "").replace("http://", "https://").replace(" ", "%20")
             for i in r.json().get("collection", {}).get("items", [])]
    pick = next((f for suf in ("~orig.jpg", "~orig.png", "~large.jpg") for f in files if f.lower().endswith(suf)), None)
    thumb = next((f for suf in ("~medium.jpg", "~small.jpg", "~thumb.jpg") for f in files if f.endswith(suf)), None)
    return [{"url": pick, "thumb": thumb, "credit": "NASA", "kind": "image", "id": f"nasa-{nasa_id}", "title": nasa_id}] if pick else []


def make(story, cfg, workdir, out_path, seed=0):
    cands = _nasa_asset(story["nasa_id"]) if story.get("nasa_id") else []
    if not story.get("nasa_id"):   # hand-written samples may give only a search query
        cands += [c for c in footage.nasa(story["query"], per_page=8) if c.get("kind") == "image"]
    pick = pick_and_locate(story, cfg, cands)
    if not pick:
        raise RuntimeError(f"the picture editor rejected {story.get('nasa_id') or story['query']}")
    img = os.path.join(workdir, "quick-src.jpg")
    got = None
    for c in [pick["cand"]] + pick.get("rest", []):
        alts = [c, dict(c, url=c["url"].replace("~orig.", "~large.")),
                dict(c, url=(c.get("thumb") or "").replace("~thumb.", "~large."))]
        for a in alts:
            if a.get("url") and footage._download(a, img):
                got = c
                break
            log("Download failed:", a.get("url"))
        if got:
            break
        pick["x"], pick["y"], pick["r"] = 0.5, 0.45, 0.12   # focus was for the first pick only
    if not got:
        raise RuntimeError("download failed")
    pick["cand"] = got
    log(f"Quick post: {pick['cand'].get('title')} focus=({pick['x']:.2f},{pick['y']:.2f}) r={pick['r']:.2f}")
    render(img, pick, story["headline"], out_path, workdir, seed=seed)
    return pick["cand"]


def trending_ig_audio(limit=8, query=None, kind="music"):
    """Instagram Audio API (Facebook-login tokens only): trending music licensed for third-party
    use, which can be attached to a Reel at publish time. Returns [(id, title, artist)]."""
    from . import instagram
    try:
        uid = instagram.user_id()
        r = http("GET", f"{instagram.base()}/ig_audio",
                 params={"audio_type": kind, "user_id": uid, "access_token": instagram._tok(),
                         **({"search_query": query} if query else {})})
        if r.status_code != 200:
            return f"error {r.status_code}: {r.text[:300]}"
        out = []
        for a in (r.json().get("audio") or r.json().get("data") or [])[:limit]:
            out.append({k: a.get(k) for k in ("audio_id", "title", "display_artist", "duration_in_ms", "is_ads_eligible")})
        return out
    except Exception as e:  # noqa: BLE001
        return f"error: {e}"


def preview(cfg):
    from . import gh
    if os.environ.get("AUDIO_LOOKUP"):
        from . import instagram
        for aid in os.environ["AUDIO_LOOKUP"].split(","):
            r = http("GET", f"{instagram.base()}/{aid.strip()}", params={"access_token": instagram._tok(), "user_id": instagram.user_id()})
            log(f"Audio {aid}: {r.status_code} {r.text[:800]}")
        uid = instagram.user_id()
        ms = instagram._try(f"{uid}/media", fields="id,media_type,media_product_type,permalink", limit=5)
        log("IG media:", json.dumps(ms)[:600])
        for m in (ms.get("data") or [])[:6]:
            r = http("GET", f"{instagram.base()}/{m['id']}", params={"fields": "comments_count,like_count", "access_token": instagram._tok()})
            log(f"IG counts {m['id']}: {r.status_code} {r.text[:200]}")
            r = http("GET", f"{instagram.base()}/{m['id']}/comments", params={"fields": "id,text,username", "access_token": instagram._tok()})
            log(f"IG comments {m['id']}: {r.status_code} {r.text[:300]}")
        try:
            from . import facebook
            tok = facebook.page_token()
            v = http("GET", f"{facebook.GRAPH}/{facebook.page_id()}/video_reels", params={"fields": "id", "limit": 3, "access_token": tok}).json()
            log("FB reels:", json.dumps(v)[:300])
            for x in (v.get("data") or [])[:5]:
                r = http("GET", f"{facebook.GRAPH}/{x['id']}/comments", params={"access_token": tok})
                log(f"FB comments {x['id']}: {r.status_code} {r.text[:300]}")
            for x in (v.get("data") or [])[:1]:
                for met in ():
                    r = http("GET", f"{facebook.GRAPH}/{x['id']}/video_insights", params={"metric": met, "access_token": tok})
                    log(f"FB insights {met}: {r.status_code} {r.text[:300]}")
        except Exception as e:
            log("FB probe failed", e)
        return
    work = os.path.abspath("out/quick")
    os.makedirs(work, exist_ok=True)
    if os.environ.get("QUICK_PLAN"):   # dry run of the daily planner: no issue, no posting
        from .common import load_state
        opts = plan_story(cfg, load_state())
        for st in opts:
            log("Planned option:", json.dumps({k: st.get(k) for k in ("nasa_id", "headline", "music_query", "score")}, ensure_ascii=False))
        from . import instagram
        t = instagram.find_audio(opts[0].get("music_query")) or {}
        log("Instagram track:", t.get("title"), "by", t.get("display_artist"))
        stories = [dict(st, source="NASA") for st in opts]
    else:
        stories = json.loads(os.environ["QUICK_STORIES"]) if os.environ.get("QUICK_STORIES") else SAMPLES
    for k, st in enumerate(stories):
        out = os.path.join(work, f"quick-{k + 1}.mp4")
        try:
            cand = make(st, cfg, work, out, seed=k)
        except Exception as e:  # noqa: BLE001
            log(f"Quick sample {k + 1} failed: {e}")
            continue
        body = f"Quick post sample (not posted).\n\n{st['headline']}\n\nImage: {cand.get('title')} ({st['source']})"
        _, url = gh.create_release_with_asset(f"quick-{os.environ.get('GITHUB_RUN_ID', 'local')}-{k + 1}",
                                              f"Quick sample: {st['headline'][:60]}", body, out)
        log(f"QUICK SAMPLE {k + 1}: {url}")


# ------------------------------------------------------------------ daily quick post
IDEAS_PROMPT = """You plan ONE "quick post" for the space page "{name}": a single striking real
NASA picture, a yellow circle on one small detail with a zoomed inset, and one bold sentence. The
best ones make people stop and look: something tiny but huge in meaning (Earth as a dot, a moon's
shadow, a lander on a surface, a runaway star, a storm bigger than Earth), something weird, or a
fresh discovery. {extra}
Already used (avoid): {used}
Give 8 different NASA image-library search queries (2 to 5 words each) likely to return such
pictures. Return JSON: {{"queries": ["..."]}}"""

PICK_PROMPT = """Pick the 3 best quick posts (best first, different pictures) for the space page "{name}" from
these real NASA pictures. Each has NASA's own caption. Rules:
- The headline (one sentence, 14 to 26 words, plain words, no hashtags, no emoji) must be TRUE
  and supported by that picture's NASA caption, or be a very well-established fact. Never invent
  numbers. Prefer a jaw-dropping scale or "that tiny thing is..." angle.
- The detail to circle must be clearly visible in the picture and small in the frame.
- Skip charts, diagrams, artist concepts, collages or multi-panel comparisons, pictures with
  text labels, people at events, and anything already used: {used}
Candidates:
{cands}
Return JSON: {{"options": [{{"nasa_id": "...", "detail": "what to circle, described for someone looking at the
picture", "headline": "...", "title": "short YouTube title, max 70 chars", "description":
"2 sentences for the post description, with the key fact and the year/mission", "hashtags":
["space", "..."] (5 to 8, no #), "music_query": "2-3 words to search Instagram's music library for
an upbeat, energising track that fits (e.g. 'epic cinematic', 'cosmic synth')", "score": 0-10 how
scroll-stopping it is, "why": "one line"}}, ...]}}"""


def search_nasa_full(query, n=5):
    r = http("GET", "https://images-api.nasa.gov/search", params={"q": query, "media_type": "image", "page_size": 20})
    if r.status_code != 200:
        return []
    out = []
    for item in r.json().get("collection", {}).get("items", []):
        d = (item.get("data") or [{}])[0]
        desc = re.sub(r"<[^>]+>", " ", d.get("description", "") or "")
        if len(desc) < 80 or any(s in (d.get("title", "") + desc[:200]).lower() for s in footage.NASA_SKIP):
            continue
        out.append({"nasa_id": d.get("nasa_id"), "title": d.get("title", ""), "date": (d.get("date_created") or "")[:10],
                    "caption": " ".join(desc.split())[:700]})
        if len(out) >= n:
            break
    return out


def plan_story(cfg, state):
    name = cfg["channel"].get("name", "Cosmic Pocket")
    used = ", ".join(state.get("used_quick", [])[-40:]) or "(none)"
    bank = cfg.get("owner_ideas") or []
    extra = ("The owner also likes these themes: " + " | ".join(bank[:8])) if bank else ""
    qs = llm.generate(IDEAS_PROMPT.format(name=name, used=used, extra=extra), cfg, role="writer").get("queries", [])[:8]
    seen, cands = set(), []
    for q in qs:
        for c in search_nasa_full(q, n=4):
            if c["nasa_id"] and c["nasa_id"] not in seen:
                seen.add(c["nasa_id"])
                cands.append(c)
    if not cands:
        raise RuntimeError("NASA search found nothing for the quick post")
    text = "\n".join(f"- id {c['nasa_id']} ({c['date']}) {c['title']}: {c['caption']}" for c in cands[:30])
    res = llm.generate(PICK_PROMPT.format(name=name, used=used, cands=text), cfg, role="writer")
    out = []
    for story in (res.get("options") or [res])[:3]:
        if story.get("nasa_id") not in seen:
            continue
        story["query"] = next((c["title"] for c in cands if c["nasa_id"] == story["nasa_id"]), "")
        story["caption_src"] = next((c["caption"] for c in cands if c["nasa_id"] == story["nasa_id"]), "")
        out.append(story)
    if not out:
        raise RuntimeError("The planner picked no usable picture")
    return out


def issue_body(meta):
    return f"""### {meta['title']}

**Quick post** (one picture, no voice, about 9 seconds). Goes out at the 9:30 PM Dubai slot.

**Watch it:** {meta['video_url']}

**On screen:** {meta['script']}

**Picture:** NASA {meta['nasa_id']}, https://images.nasa.gov/details/{meta['nasa_id']}
NASA's caption (check the headline against it):
> {meta.get('caption_src', '')[:600]}

**Music:** our own upbeat track on YouTube and Facebook. Instagram gets a licensed track from its
own library, searched with "{meta.get('ig_audio_query', '')}".

**Caption**
```
{meta['caption']}
```

Comment `/approve`, `/now` or `/reject`."""


def daily(cfg, state, labels):
    """Make one quick post and open its review issue. Returns the issue or None."""
    from . import gh
    work = os.path.abspath("out/quick-daily")
    os.makedirs(work, exist_ok=True)
    out = os.path.join(work, "quick.mp4")
    story = None
    for opt in plan_story(cfg, state):
        log(f"Quick post option: {opt.get('nasa_id')} | {opt.get('headline')}")
        try:
            make(opt, cfg, work, out, seed=len(state.get("used_quick", [])))
            story = opt
            break
        except Exception as e:  # noqa: BLE001
            log(f"Quick post option skipped: {e}")
    if not story:
        raise RuntimeError("no quick-post option had a usable picture")
    import datetime as dt
    tag = f"q-{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d-%H%M%S')}"
    _, url = gh.create_release_with_asset(tag, story["title"], "Quick post awaiting review.", out)
    tags = [h.lstrip("#") for h in story.get("hashtags", [])][:8]
    caption = "\n\n".join(p for p in [story["headline"], story.get("description", ""),
                                       "Image: NASA", " ".join(f"#{h}" for h in tags)] if p)
    meta = {"title": story["title"], "script": story["headline"], "description": story.get("description", "") + "\n\nImage: NASA",
            "hashtags": tags, "caption": caption, "video_url": url, "tag": tag, "seconds": 9.0, "quick": True,
            "nasa_id": story["nasa_id"], "caption_src": story.get("caption_src", ""),
            "ig_audio_query": story.get("music_query", "upbeat cinematic"),
            "review": {"overall": story.get("score"), "verdict": "quick post", "note": story.get("why", "")}}
    issue = gh.create_issue(f"Review (quick): {story['title']}", gh.write_meta(issue_body(meta), meta), labels + ["quick"])
    state.setdefault("used_quick", []).append(story["title"])
    log(f"Created quick review issue #{issue['number']}")
    return issue
# probe 1798093344
