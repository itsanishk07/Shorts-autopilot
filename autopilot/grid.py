"""Grid quick post: a 3x3 board of real NASA/ESA pictures, each labelled, popping in one by one.
First use: the owner's "types of galaxies" post (Dec 25, 2026). No voice, about 13 seconds."""
import datetime as dt
import os
import random
import re
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import agents, footage, quick
from .common import log

W, H, FPS = quick.W, quick.H, quick.FPS

# (label, NASA image-library searches, words one of which must be in the TITLE, words that rule a picture out)
GALAXIES = [
    ("Spiral", ["Hubble M101", "Messier 101 Hubble", "Whirlpool Galaxy Hubble", "M51 Hubble", "Messier 101 Pinwheel Galaxy", "Messier 74 spiral galaxy", "spiral galaxy Hubble", "face-on spiral galaxy"],
     ["M101", "Messier 101", "M 101", "Pinwheel", "Whirlpool", "M51", "M74", "Messier 74", "spiral"], ["dwarf", "barred", "lenticular", "elliptical"]),
    ("Barred spiral", ["NGC 1300 barred spiral galaxy", "NGC 1300 Hubble", "barred spiral galaxy Hubble"],
     ["NGC 1300", "barred"], ["dwarf"]),
    ("Elliptical", ["Hubble elliptical galaxy", "giant elliptical galaxy", "elliptical galaxy", "Messier 87 Hubble",
                    "Messier 49", "Messier 59", "NGC 4150", "NGC 1132"],
     ["elliptical", "M87", "Messier 87", "Messier 49", "Messier 59", "NGC 4150", "NGC 1132"], ["jet", "black hole", "spiral", "lenticular"]),
    ("Lenticular", ["NGC 5866 Spindle Galaxy", "lenticular galaxy Hubble", "lenticular galaxy", "Sombrero"],
     ["NGC 5866", "lenticular", "Spindle"], ["dwarf"]),
    ("Irregular", ["NGC 1427A irregular galaxy", "irregular galaxy Hubble", "irregular galaxy", "NGC 4449"],
     ["NGC 1427A", "irregular", "NGC 4449"], []),
    ("Dwarf", ["NGC 4214 dwarf galaxy Hubble", "dwarf galaxy Hubble", "dwarf galaxy", "NGC 5474"],
     ["NGC 4214", "dwarf", "NGC 5474"], ["spheroidal", "illustration"]),
    ("Starburst", ["Hubble M82", "Messier 82 starburst galaxy Hubble", "M82 Cigar Galaxy", "starburst galaxy Hubble", "starburst galaxy"],
     ["M82", "Messier 82", "Cigar", "starburst"], []),
    ("Merging", ["Antennae Galaxies Hubble", "Arp 273", "interacting galaxies Hubble", "merging galaxies Hubble"],
     ["Antennae", "Arp 273", "interacting", "merging", "merger", "colliding"], []),
    ("Polar ring", ["polar ring galaxy Hubble", "ring galaxy Hubble", "polar ring"],
     ["polar ring"], ["Saturn", "Uranus", "Neptune", "nebula", "rings and arcs"]),
]
# visible-light photos only: no X-ray, ultraviolet or infrared overlays, no multi-panel figures
BAN_ALL = ["spitzer", "wide-field infrared", "infrared survey", "x-ray", "chandra", "nustar", "ultraviolet", "galex", "pulse", "panel", "montage", "collage"]
# how far to zoom into each picture's centre (small galaxies in wide fields)
ZOOM = {"Lenticular": 2.2, "Irregular": 1.7, "Elliptical": 1.3, "Dwarf": 1.3}
TITLE = "We live in one of these"
SUB = "9 kinds of galaxy, real Hubble images"
HOME = "Barred spiral"   # the Milky Way's type: the payoff circle lands here


def fetch(workdir):
    tiles, used = [], set()
    for label, queries, must, ban in GALAXIES:
        got = None
        for q in queries:
            for c in quick.search_nasa_full(q, n=20):
                title, text = c["title"].lower(), (c["title"] + " " + c["caption"][:300]).lower()
                if c["nasa_id"] in used:
                    continue
                ok = (any(m.lower() in title for m in must) and not any(b.lower() in title for b in ban)
                      and not any(b in text for b in BAN_ALL))
                log(f"  {label} | {q} | {'OK ' if ok else 'no '} {c['nasa_id']} | {c['title'][:90]}")
                if not ok:
                    continue
                if any(x in text for x in ("illustration", "artist's concept", "artist concept", "diagram", "chart",
                                           "graphic", "annotated", "labeled", "compass")):
                    continue
                assets = quick._nasa_asset(c["nasa_id"])
                if not assets:
                    continue
                a = assets[0]
                path = os.path.join(workdir, f"g{len(tiles)}.jpg")
                for url in (a["url"].replace("~orig.", "~large."), a["url"], a.get("thumb") or ""):
                    if url and footage._download(dict(a, url=url), path):
                        got = dict(c, label=label, path=path)
                        break
                if got:
                    break
            if got:
                break
        if not got:
            raise RuntimeError(f"no real picture found for {label}")
        used.add(got["nasa_id"])
        log(f"Grid tile {label}: {got['nasa_id']} | {got['title']} | {got['caption'][:160]}")
        tiles.append(got)
    return tiles


def _name(t):
    # the picture's own galaxy: named in its title, or in the caption's first sentence (later sentences
    # often compare it with other galaxies, so a name there could be the wrong one)
    pat = r"\b(NGC \d+[A-Z]?|IC \d+|Arp \d+|M ?\d{1,3}|Messier \d{1,3}|Antennae)\b"
    first = re.split(r"(?<=[a-z0-9)])\. ", t["caption"])[0]
    m = re.search(pat, t["title"]) or re.search(pat, first)
    return m.group(1).replace("Messier ", "M").replace("M ", "M") if m else ""


def _credit(tiles):
    text = " ".join((t["title"] + " " + t["caption"]).lower() for t in tiles)
    return "NASA, ESA, Hubble" + (" & Webb" if ("webb" in text or "jwst" in text) else "")


def _square(path, size, zoom=1.0):
    im = Image.open(path).convert("RGB")
    w, h = im.size
    s = int(min(w, h) / zoom)
    cx, cy = w // 2, h // 2
    if zoom > 1.0:   # centre on the galaxy: the brightest smooth glow, not single stars
        small = im.convert("L").resize((200, max(1, int(200 * h / w))))
        a = np.asarray(small.filter(ImageFilter.GaussianBlur(6)), np.float32)
        a = np.clip(a - np.percentile(a, 90), 0, None)
        if a.sum() > 0:
            ys, xs = np.indices(a.shape)
            cx = int((xs * a).sum() / a.sum() * w / a.shape[1])
            cy = int((ys * a).sum() / a.sum() * h / a.shape[0])
    x0 = min(max(cx - s // 2, 0), w - s)
    y0 = min(max(cy - s // 2, 0), h - s)
    im = im.crop((x0, y0, x0 + s, y0 + s))
    return im.resize((size, size), Image.LANCZOS)


def render(tiles, out_path, workdir, seconds=13.0, seed=0, style="lofi"):
    tile, gap, label_h = 318, 22, 86
    gx = (W - 3 * tile - 2 * gap) // 2
    gy = 450
    bg = np.zeros((H, W, 3), np.uint8)
    bg[:] = (8, 10, 18)
    base = Image.fromarray(bg).convert("RGBA")
    d = ImageDraw.Draw(base)
    f1, f2, f3 = quick._font(88), quick._font(50), quick._font(40)
    tw = d.textlength(TITLE, font=f1)
    d.text(((W - tw) / 2, 230), TITLE, font=f1, fill=(255, 255, 255, 255))
    sw = d.textlength(SUB, font=f2)
    d.text(((W - sw) / 2, 360), SUB, font=f2, fill=quick.YELLOW + (255,))
    cells = []
    for i, tl in enumerate(tiles):
        r, c = divmod(i, 3)
        x, y = gx + c * (tile + gap), gy + r * (tile + label_h + gap)
        im = _square(tl["path"], tile, ZOOM.get(tl["label"], 1.0)).convert("RGBA")
        lab = Image.new("RGBA", (tile, label_h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lab)
        lw = ld.textlength(tl["label"], font=f3)
        ld.text(((tile - lw) / 2, 8), tl["label"], font=f3, fill=(255, 255, 255, 255))
        nm = _name(tl)
        if nm:
            f4 = quick._font(28)
            ld.text(((tile - ld.textlength(nm, font=f4)) / 2, 54), nm, font=f4, fill=(160, 165, 185, 255))
        cells.append((x, y, im, lab))
    foot = "Images: " + _credit(tiles)
    fw = d.textlength(foot, font=quick._font(34))
    d.text(((W - fw) / 2, H - 140), foot, font=quick._font(34), fill=(170, 170, 185, 255))
    audio = os.path.join(workdir, "grid-music.wav")
    quick.energetic_track(audio, seconds, seed=seed, style=style)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-i", audio, "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    start, step = 0.6, 0.75
    t_pay = start + 9 * step + 1.4            # all tiles in, a beat to look, then the payoff
    home = next((i for i, tl in enumerate(tiles) if tl["label"] == HOME), None)
    pay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if home is not None:
        pd = ImageDraw.Draw(pay)
        hx, hy = cells[home][0], cells[home][1]
        for i, (x, y, _, _) in enumerate(cells):
            if i != home:
                pd.rectangle((x, y, x + tile, y + tile + label_h), fill=(4, 5, 10, 170))
        pd.rounded_rectangle((hx - 12, hy - 12, hx + tile + 12, hy + tile + label_h + 4), 22,
                             outline=quick.YELLOW + (255,), width=8)
        pd.rectangle((0, 180, W, 440), fill=(8, 10, 18, 255))      # the payoff replaces the title
        for txt, fy, fs, col in (("You are here", 205, 104, (255, 255, 255, 255)),
                                 ("The Milky Way is a barred spiral", 340, 50, quick.YELLOW + (255,))):
            f5 = quick._font(fs)
            pd.text(((W - pd.textlength(txt, font=f5)) / 2, fy), txt, font=f5, fill=col)
    for k in range(int(seconds * FPS)):
        t = k / FPS
        frame = base.copy()
        for i, (x, y, im, lab) in enumerate(cells):
            a = quick._pop(t, start + i * step)
            if a <= 0:
                continue
            if a < 1:
                sim = im.resize((max(1, int(tile * a)), max(1, int(tile * a))))
                frame.alpha_composite(sim, (int(x + (tile - sim.width) / 2), int(y + (tile - sim.height) / 2)))
            else:
                frame.alpha_composite(im, (x, y))
                frame.alpha_composite(lab, (x, y + tile))
        if home is not None and t >= t_pay:
            fa = min(1.0, (t - t_pay) / 0.35)
            frame.alpha_composite(pay if fa >= 1 else Image.blend(Image.new("RGBA", (W, H), (0, 0, 0, 0)), pay, fa))
        p.stdin.write(np.asarray(frame.convert("RGB")).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    frame.convert("RGB").save(os.path.join(workdir, "grid-final.jpg"), quality=90)
    return out_path


def make_post(cfg, state, labels):
    """Make the galaxy grid, open its review issue (posted at the 9:30 PM quick slot after /approve)."""
    from . import gh, instagram
    work = os.path.abspath("out/grid")
    os.makedirs(work, exist_ok=True)
    tiles = fetch(work)
    style = random.choice([s for s in ("lofi", "piano") if s not in state.get("recent_quick_styles", [])[-2:]] or ["lofi"])
    out = os.path.join(work, "grid.mp4")
    render(tiles, out, work, seed=random.randrange(1000), style=style)
    genre = quick.pick_genre(state)
    track = {}
    try:
        track = instagram.find_audio(genre, avoid=state.get("used_audio_ids", [])[-30:]) or {}
    except BaseException as e:  # noqa: BLE001
        log("Could not pick the Instagram track now:", e)
    tag = f"q-grid-{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d-%H%M%S')}"
    _, url = gh.create_release_with_asset(tag, TITLE, "Grid quick post awaiting review.", out)
    _, still = gh.create_release_with_asset(tag + "-still", TITLE + " (last frame)", "Last frame.",
                                            os.path.join(work, "grid-final.jpg"))
    names = [t["label"].lower() for t in tiles]
    rows = [", ".join(names[i:i + 3]) for i in (0, 3, 6)]
    headline = "We live in one of these. The Milky Way is a barred spiral."
    desc = (f"9 kinds of galaxy, all real Hubble images. Top row: {rows[0]}. Middle: {rows[1]}. Bottom: {rows[2]}. "
            "Which one would you want to live in?")
    credit = _credit(tiles)
    tags = ["space", "galaxy", "galaxies", "hubble"] + (["jwst"] if "Webb" in credit else []) + ["astronomy", "nasa", "universe"]
    caption = "\n\n".join([headline, desc, "Images: " + credit.replace(" & ", " and "), " ".join(f"#{h}" for h in tags)])
    meta = {"title": "We Live in One of These: 9 Kinds of Galaxy", "script": headline, "description": desc + "\n\nImages: NASA, ESA",
            "hashtags": tags, "caption": caption, "video_url": url, "tag": tag, "seconds": 13.0, "quick": True,
            "nasa_id": ",".join(t["nasa_id"] for t in tiles), "music_style": style, "ig_audio_query": genre,
            "ig_audio_id": str(track.get("audio_id") or ""),
            "ig_audio_name": " by ".join(x for x in (track.get("title"), track.get("display_artist")) if x),
            "review": {"overall": None, "verdict": "quick post", "note": "Owner's idea: 3x3 grid of real galaxy photos, each labelled."}}
    try:   # the critic marks the post like any other script: each tile is a beat, its NASA title the visual
        draft = {"title": meta["title"], "format": "grid quick post: 9 labelled real photos, no voice, 12 s, music only",
                 "trend_reason": "Owner's own idea: one board showing the types of galaxy with real photos.",
                 "beats": [{"text": TITLE + ". " + SUB + ".", "visual": "title card", "kicker": ""}]
                          + [{"text": t["label"], "visual": f"NASA {t['nasa_id']}: {t['title']}", "kicker": t["label"]}
                             for t in tiles]
                          + [{"text": "You are here. The Milky Way is a barred spiral.",
                              "visual": "the barred spiral tile circled, the others dimmed", "kicker": "YOU ARE HERE"}],
                 "sources": [f"https://images.nasa.gov/details/{t['nasa_id']}" for t in tiles]}
        rv = agents.critic(cfg, [draft], {"summary": ""}, [])[0]
        if rv.get("overall") is not None:
            meta["review"] = rv
            log(f"Critic: {rv.get('overall')}/10 | {rv.get('note', '')}")
    except Exception as e:  # noqa: BLE001
        log("Critic could not review the grid:", e)
    rows = "\n".join(f"| {t['label']} | [{t['nasa_id']}](https://images.nasa.gov/details/{t['nasa_id']}) | {t['title']} |"
                     for t in tiles)
    music_ig = f'"{meta["ig_audio_name"]}" ({genre})' if meta["ig_audio_name"] else f'a {genre} track from its library'
    body = f"""### {meta['title']}

**Grid quick post** (9 real pictures, labelled, no voice, about 13 seconds). Goes out at the 9:30 PM Dubai slot.

**Watch it:** {url}
**Last frame:** {still}

| Label | NASA picture | NASA title (check the label against it) |
|---|---|---|
{rows}

**Music:** YouTube and Facebook get our own {style} track. Instagram gets {music_ig}.

{agents.review_markdown(meta["review"]) if meta["review"].get("overall") is not None else ""}

**Caption**
```
{caption}
```

Comment `/approve`, `/now` or `/reject`."""
    issue = gh.create_issue(f"Review (quick): {meta['title']}", gh.write_meta(body, meta), labels + ["quick"])
    state.setdefault("used_quick", []).append(meta["title"])
    state.setdefault("recent_quick_styles", []).append(style)
    state.setdefault("recent_ig_genres", []).append(genre)
    if track.get("audio_id"):
        state.setdefault("used_audio_ids", []).append(str(track["audio_id"]))
    log(f"Created grid review issue #{issue['number']}")
    return issue
