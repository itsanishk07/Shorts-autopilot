"""2026 in space: a year-end recap reel in the trending "numbers filled with clips" style.

1. Black screen, a huge "2026". On every beat one more piece of a digit fills with a picture.
2. The drop: full-screen pictures of the year's events, one per beat, each with its date.
3. Finale: a small fireworks clip scales up to full screen with a white flash.

Pictures: NASA (public domain), picked by the Haiku picture editor; an AI still where NASA has
nothing (Starship catch); free Pixabay fireworks for the finale. Music: the cuts follow the beats of
the owner's chosen Instagram sound when its preview can be downloaded (Instagram plays that sound
on the post); the YouTube/Facebook version carries our own upbeat track at the same tempo."""
import json
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import footage, llm, quick, sound
from .common import http, log

W, H, FPS = 1080, 1920, 30

# Checked against Royal Museums Greenwich, "Year in review: 2026 in space and astronomy".
EVENTS = [
    {"date": "MAR", "label": "DART'S PUSH MOVED TWO ASTEROIDS AROUND THE SUN", "q": ["DART Dimorphos", "Didymos Dimorphos", "DART spacecraft asteroid"], "line": "the asteroid Dimorphos or the DART spacecraft"},
    {"date": "APR 1", "label": "ARTEMIS II: HUMANS FARTHER FROM EARTH THAN EVER", "q": ["Artemis II", "Artemis II Orion Moon"], "line": "the Artemis II mission: the crew, the SLS rocket or Orion near the Moon"},
    {"date": "AUG 12", "label": "TOTAL SOLAR ECLIPSE OVER SPAIN AND ICELAND", "q": ["total solar eclipse corona", "total solar eclipse"], "line": "a total solar eclipse with the corona visible"},
    {"date": "AUG 12", "label": "PERSEIDS UNDER A MOONLESS SKY", "q": ["Perseid meteor shower", "Perseid meteor"], "line": "a meteor streaking across a starry night sky"},
    {"date": "AUG 28", "label": "A DEEP RED LUNAR ECLIPSE", "q": ["total lunar eclipse", "lunar eclipse"], "line": "a red Moon during a lunar eclipse"},
    {"date": "AUG 30", "label": "THE ROMAN SPACE TELESCOPE LAUNCHES", "q": ["Roman Space Telescope", "Nancy Grace Roman Space Telescope"], "line": "the Nancy Grace Roman Space Telescope"},
    {"date": "NOV 14", "label": "STARSHIP'S UPPER STAGE CAUGHT BY THE TOWER", "q": ["Starship Human Landing System", "Starship"], "line": "SpaceX Starship"},
    {"date": "NOV 18", "label": "VOYAGER 1 IS ONE LIGHT-DAY FROM EARTH", "q": ["Voyager", "Voyager spacecraft illustration", "Voyager golden record", "Voyager 1 interstellar"], "line": "the Voyager spacecraft"},
    {"date": "DEC 7", "label": "ROMAN'S FIRST LOOK AT THE UNIVERSE", "q": ["Hubble deep field galaxies", "Webb deep field galaxies"], "line": "a deep field of many galaxies"},
]


# ------------------------------------------------------------------ music
def latin_track(path, seconds, bpm=128, seed=2026, offset=0.0):
    """Our own light, summery Latin-dance loop (no samples, no borrowed melody): a dembow groove,
    a soft round bass, shaker, and bright marimba chords on a I-V-vi-IV progression."""
    SR = sound.SR
    rng = np.random.default_rng(seed)
    n = int(SR * (seconds + 0.6))
    six = 60 / bpm / 4                                   # one sixteenth note
    mix = np.zeros(n)

    def put(sig, at, gain=1.0):
        a = int((at + offset) * SR)
        if a < n:
            e = min(n, a + len(sig))
            mix[a:e] += sig[:e - a] * gain

    def env(sec, decay):
        tt = np.arange(int(SR * sec)) / SR
        return tt, np.exp(-tt * decay)

    kt, ke = env(0.22, 18)
    kick = np.sin(2 * np.pi * np.cumsum(50 + 70 * np.exp(-kt * 45)) / SR) * ke * 0.75
    st, se = env(0.12, 34)
    rim = (rng.standard_normal(len(st)) * 0.35 + np.sin(2 * np.pi * 1800 * st) * 0.4) * se * 0.32
    ht, he = env(0.04, 90)
    shaker = np.diff(rng.standard_normal(len(ht) + 1)) * he * 0.07
    root = 174.61                                        # F3: a sunny major key
    prog = [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]]          # I - V - vi - IV
    mt, me = env(0.32, 9)
    def marimba(f):
        return (np.sin(2 * np.pi * f * mt) + 0.25 * np.sin(2 * np.pi * f * 4 * mt) * np.exp(-mt * 30)) * me
    bt, be = env(0.30, 5)
    steps = int(seconds / six) + 2
    for k in range(steps):
        t0 = k * six
        pos = k % 16
        bar = k // 16
        chord = prog[bar % 4]
        if k >= 16 or pos in (0, 8):                         # groove settles in after one bar
            if pos in (0, 4, 8, 12):
                put(kick, t0)
            if pos in (3, 6, 11, 14) and k >= 16:
                put(rim, t0)
        put(shaker, t0, 1.0 if pos % 2 else 0.55)
        if pos in (0, 3, 8, 11):                              # round sine bass, tresillo feel
            f = root / 2 * 2 ** (chord[0] / 12)
            put(np.sin(2 * np.pi * f * bt) * be * np.minimum(1, bt * 200) * 0.38, t0)
        if pos in (2, 6, 10, 13):                             # off-beat marimba chords
            put(sum(marimba(root * 2 * 2 ** (c / 12)) for c in chord) * 0.07, t0)
        if pos in (0, 3, 6, 10, 12) and k >= 32:               # a little arpeggio sparkle later on
            c = chord[(k // 2) % 3]
            put(marimba(root * 4 * 2 ** (c / 12)) * 0.05, t0)
    mix = np.tanh(mix * 1.1)
    t = np.arange(n) / SR
    mix *= np.clip((seconds + 0.6 - t) / 0.8, 0, 1)
    mix /= np.max(np.abs(mix)) + 1e-9
    d = int(SR * 0.006)
    sound._write(path, np.stack([mix, np.concatenate([np.zeros(d), mix[:-d]])], axis=1) * 0.75)
    return path


# ------------------------------------------------------------------ beats
def detect_beats(path, seconds):
    """Beat grid from the audio: onset envelope, tempo by autocorrelation, phase by best fit."""
    sr = 22050
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    hop, win = 512, 1024
    n = max(1, (len(x) - win) // hop)
    energy = np.array([np.sum(x[i * hop:i * hop + win] ** 2) for i in range(n)]) + 1e-9
    env = np.maximum(0, np.diff(np.log(energy), prepend=np.log(energy[0])))
    env = env - env.mean()
    fps = sr / hop
    best, bpm = -1e9, 120.0
    for b in np.arange(80, 170, 0.5):
        lag = fps * 60 / b
        i = int(round(lag))
        if i >= len(env):
            continue
        score = np.dot(env[:-i], env[i:]) + 0.5 * (np.dot(env[:-2 * i], env[2 * i:]) if 2 * i < len(env) else 0)
        if score > best:
            best, bpm = score, b
    period = 60 / bpm
    phases = np.linspace(0, period, 24, endpoint=False)
    def fit(ph):
        idx = (np.arange(ph, seconds, period) * fps).astype(int)
        idx = idx[idx < len(env)]
        return env[idx].sum()
    phase = max(phases, key=fit)
    return float(bpm), [float(t) for t in np.arange(phase, seconds, period)]


# ------------------------------------------------------------------ pictures
def _cover(im, w=W, h=H, z=1.08):
    k = max(w * z / im.width, h * z / im.height)
    im = im.resize((int(im.width * k) + 1, int(im.height * k) + 1), Image.LANCZOS)
    x, y = (im.width - int(w * z)) // 2, (im.height - int(h * z)) // 2
    return im.crop((x, y, x + int(w * z), y + int(h * z)))


def fetch_pictures(cfg, work):
    pics = []
    for k, ev in enumerate(EVENTS):
        path = os.path.join(work, f"ev{k}.jpg")
        got = False
        if ev.get("q"):
            cands, ids = [], set()
            for q in ev["q"]:
                for c in quick.search_nasa_full(q, n=6):
                    if c["nasa_id"] not in ids and len(cands) < 10:
                        ids.add(c["nasa_id"])
                        cands += quick._nasa_asset(c["nasa_id"])
            thumbs, keep = [], []
            for c in cands[:10]:
                b = footage._thumb_bytes(c)
                if b:
                    thumbs.append(b)
                    keep.append(c)
            fit = llm.pick_images(f"A striking full-screen photo of {ev['line']}. Reject pictures with text, "
                                  "logos, diagrams, people at desks or press events.", thumbs, cfg)
            # the date and label say what it is, so a loosely fitting NASA picture beats a gap
            order = [keep[i] for i in fit] if fit else keep[:2]
            for c in order:
                alts = [c, dict(c, url=c["url"].replace("~orig.", "~large."))]
                if any(footage._download(a, path) for a in alts):
                    got = True
                    log(f"Recap {ev['date']}: {c['id']}")
                    break
        if not got and ev.get("ai"):
            got = bool(footage.ai_image(ev["ai"] + ", vertical 9:16, no text", path, 2026 + k))
            if got:
                log(f"Recap {ev['date']}: AI still")
        if got:
            pics.append(dict(ev, img=_cover(Image.open(path).convert("RGB"))))
        else:
            log(f"Recap {ev['date']}: no picture, event left out")
    return pics


def fireworks_frames(work, seconds, n):
    """Free Pixabay fireworks clip as RGB frames (cover-cropped), or None."""
    for c in footage.pixabay("fireworks night sky")[:4]:
        path = os.path.join(work, "fireworks.mp4")
        if not footage._download(c, path):
            continue
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", "1", "-t", f"{seconds:.2f}", "-i", path, "-vf",
                              f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        fr = np.frombuffer(raw, np.uint8)
        if fr.size >= W * H * 3 * 10:
            return fr[: (fr.size // (W * H * 3)) * W * H * 3].reshape(-1, H, W, 3)[:n]
    return None


# ------------------------------------------------------------------ the 2026 mask
def digit_pieces():
    """Mask of a tall, heavy "2026" and its pieces: 4 horizontal bands per digit."""
    font = quick._font(700)
    big = Image.new("L", (3200, 1100), 0)
    d = ImageDraw.Draw(big)
    d.text((40, 40), "2026", font=font, fill=255)
    big = big.crop(big.getbbox())
    tw, th = W - 70, 1180                    # stretched tall, like the trend's condensed numerals
    m = big.resize((tw, th), Image.LANCZOS)
    full = Image.new("L", (W, H), 0)
    ox, oy = (W - tw) // 2, (H - th) // 2 - 60
    full.paste(m, (ox, oy))
    a = np.asarray(full)
    cols = a.max(axis=0) > 40
    runs, start = [], None
    for x, c in enumerate(cols):
        if c and start is None:
            start = x
        if not c and start is not None:
            runs.append((start, x))
            start = None
    if start is not None:
        runs.append((start, W))
    runs = sorted(runs, key=lambda r: r[1] - r[0], reverse=True)[:4]
    runs.sort()
    pieces = []
    bands = 4
    for x0, x1 in runs:
        for b in range(bands):
            y0 = oy + th * b // bands
            y1 = oy + th * (b + 1) // bands
            pm = np.zeros_like(a)
            pm[y0:y1, x0:x1] = a[y0:y1, x0:x1]
            pieces.append(pm)
    return a, pieces


# ------------------------------------------------------------------ render
def _label(img, date, text):
    im = img.copy().convert("RGBA")
    shade = np.zeros((H, W, 4), np.uint8)
    ramp = np.clip((np.arange(H) - H * 0.62) / (H * 0.25), 0, 1) * 200
    shade[..., 3] = ramp[:, None].astype(np.uint8)
    im.alpha_composite(Image.fromarray(shade, "RGBA"))
    d = ImageDraw.Draw(im)
    f1, f2 = quick._font(46), quick._font(64)
    d.text((60, H - 520), date, font=f1, fill=(242, 196, 48, 255))
    lines = quick._wrap(d, text, f2, W - 120)
    for i, ln in enumerate(lines):
        d.text((60, H - 450 + i * 72), ln, font=f2, fill=(255, 255, 255, 255))
    return im.convert("RGB")


HOLD = 5   # beats each event stays on screen, so its words can be read (about 2.4 s at 126 BPM)


def _crop(im, k, z):
    """One of a few framings of the same picture, so the picture can cut on every beat."""
    cx, cy = [(0.5, 0.5), (0.35, 0.42), (0.65, 0.58), (0.5, 0.36), (0.42, 0.62)][k % 5]
    w, h = W / z, H / z
    x0 = min(max(cx * W - w / 2, 0), W - w)
    y0 = min(max(cy * H - h / 2, 0), H - h)
    return im.crop((int(x0), int(y0), int(x0 + w), int(y0 + h))).resize((W, H), Image.BILINEAR)


def render(pics, beats, seconds, out_path, audio_path, fw=None):
    """Timeline, in beats: the 2026 digits fill one piece per beat; one beat with the whole 2026;
    the drop: each event holds HOLD beats with its date and words, the picture re-framed on every
    beat; the finale: fireworks scale up to full screen with a white flash, then 2026."""
    mask, pieces = digit_pieces()
    n_pieces = len(pieces)
    grid = beats
    fill_end = n_pieces
    ev_start = fill_end + 1
    ev_end = ev_start + len(pics) * HOLD
    t_ev, t_fin = grid[ev_start], grid[ev_end]
    shade = np.zeros((H, W, 4), np.uint8)
    shade[..., 3] = (np.clip((np.arange(H) - H * 0.58) / (H * 0.25), 0, 1) * 215)[:, None].astype(np.uint8)
    shade = Image.fromarray(shade, "RGBA")
    f1, f2 = quick._font(50), quick._font(70)
    bigs = [p["img"].resize((int(W * 1.25), int(H * 1.25)), Image.LANCZOS).resize((W, H), Image.LANCZOS) for p in pics]
    canvas = (mask.astype(np.float32) / 255 * 0.10 * 255).astype(np.uint8)[..., None].repeat(3, axis=2)
    boxes = []
    for j, pm in enumerate(pieces):
        ys, xs = np.nonzero(pm)
        if not len(ys):
            boxes.append(None)
            continue
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        al = (pm[y0:y1, x0:x1].astype(np.float32) / 255)[..., None]
        src = np.asarray(pics[j % len(pics)]["img"].resize((W, H)))[y0:y1, x0:x1].astype(np.float32)
        boxes.append((y0, y1, x0, x1, al, src))
    revealed = set()
    title = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(title)
    ft = quick._font(64)
    tt = "2026 IN SPACE"
    td.text(((W - td.textlength(tt, font=ft)) / 2, 150), tt, font=ft, fill=(242, 196, 48, 255))  # above the digits
    title = np.asarray(title)
    ta = title[..., 3:4].astype(np.float32) / 255
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", audio_path, "-t", f"{seconds:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    cache = {}
    total = int(seconds * FPS)
    for k in range(total):
        t = k / FPS
        if t < t_ev:
            out = canvas.copy()
            for j in range(fill_end):
                if grid[j] > t or boxes[j] is None:
                    continue
                y0, y1, x0, x1, al, src = boxes[j]
                flash = max(0.0, 1 - (t - grid[j]) / 0.18)
                if flash <= 0 and j not in revealed:
                    reg = canvas[y0:y1, x0:x1].astype(np.float32)
                    canvas[y0:y1, x0:x1] = (reg * (1 - al) + src * al).astype(np.uint8)
                    revealed.add(j)
                    out[y0:y1, x0:x1] = canvas[y0:y1, x0:x1]
                elif flash > 0:
                    reg = out[y0:y1, x0:x1].astype(np.float32)
                    fill = src * (1 - flash) + 255 * flash
                    out[y0:y1, x0:x1] = (reg * (1 - al) + fill * al).astype(np.uint8)
            if t >= grid[fill_end - 1] + 0.2:   # the whole 2026 glows once before the drop
                pulse = max(0.0, 1 - (t - grid[fill_end - 1] - 0.2) / 0.4) * 0.3
                if pulse > 0:
                    out = np.clip(out.astype(np.float32) + 255 * pulse * (mask[..., None] / 255), 0, 255).astype(np.uint8)
            out = (out * (1 - ta) + title[..., :3] * ta).astype(np.uint8)
        elif t < t_fin:
            b = max(0, sum(1 for g in grid[ev_start:ev_end] if g <= t) - 1)
            i, c = min(len(pics) - 1, b // HOLD), b % HOLD
            key = (i, c)
            if key not in cache:
                cache.clear()
                im = bigs[i] if c == 0 else _crop(pics[i]["img"].resize((W, H)), c, 1.18 + 0.06 * (c % 2))
                im = im.convert("RGBA")
                im.alpha_composite(shade)
                d = ImageDraw.Draw(im)
                d.text((60, H - 560), pics[i]["date"], font=f1, fill=(242, 196, 48, 255))
                for n, ln in enumerate(quick._wrap(d, pics[i]["label"], f2, W - 120)):
                    d.text((60, H - 485 + n * 80), ln, font=f2, fill=(255, 255, 255, 255))
                cache[key] = np.asarray(im.convert("RGB"))
            out = cache[key]
            since = t - grid[ev_start + b]
            if since < 0.07 and c == 0:   # a flash only when a new event starts
                out = np.clip(out.astype(np.float32) + 170 * (1 - since / 0.07), 0, 255).astype(np.uint8)
        else:
            since = t - t_fin
            if fw is not None and len(fw):
                bg = fw[min(len(fw) - 1, int(since * FPS))]
            else:
                bg = np.asarray(pics[-1]["img"].resize((W, H)))
            s = min(1.0, 0.35 + since / 0.6)
            sw, sh = int(W * s), int(H * s)
            cv = np.zeros((H, W, 3), np.uint8)
            small = np.asarray(Image.fromarray(bg).resize((sw, sh), Image.BILINEAR))
            cv[(H - sh) // 2:(H - sh) // 2 + sh, (W - sw) // 2:(W - sw) // 2 + sw] = small
            out = cv
            if s >= 1.0 and since < 0.75:
                fl = max(0.0, 1 - (since - 0.6) / 0.15)
                out = np.clip(out.astype(np.float32) + 255 * fl, 0, 255).astype(np.uint8)
            if since > 0.9:
                im = Image.fromarray(out)
                d = ImageDraw.Draw(im)
                f = quick._font(170)
                d.text(((W - d.textlength("2026", font=f)) / 2, H * 0.38), "2026", font=f, fill=(255, 255, 255))
                f3 = quick._font(56)
                sub = "WHAT A YEAR IN SPACE"
                d.text(((W - d.textlength(sub, font=f3)) / 2, H * 0.38 + 200), sub, font=f3, fill=(242, 196, 48))
                out = np.asarray(im)
        p.stdin.write(np.ascontiguousarray(out).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    return out_path, {"drop": t_ev, "finale": t_fin}


def build(cfg):
    from . import instagram
    work = os.path.abspath("out/recap")
    os.makedirs(work, exist_ok=True)
    seconds = None
    song = None
    aid = os.environ.get("RECAP_AUDIO_ID", "").strip()
    if aid:
        r = http("GET", f"{instagram.base()}/{aid}", params={"access_token": instagram._tok(), "user_id": instagram.user_id()})
        url = r.json().get("download_url") if r.status_code == 200 else None
        if url:
            song = os.path.join(work, "song.mp4")
            rr = http("GET", url, timeout=120)
            if rr.status_code == 200:
                open(song, "wb").write(rr.content)
                log("Song preview length:", r.json().get("duration_in_ms"), "ms")
            else:
                song = None
    if song:
        bpm, beats = detect_beats(song, 30.0)
    else:
        bpm = 124.0
        beats = [0.4]
    period = 60 / bpm
    first = beats[0] % period
    pics_n = len(EVENTS)
    beats = [first + i * period for i in range(400)]   # one steady grid on the song's beat, as long as needed
    log(f"Recap: {seconds:.1f}s, {bpm:.1f} BPM, first beat {beats[0]:.2f}s, {len(beats)} beats")
    pics = fetch_pictures(cfg, work)
    if len(pics) < 5:
        raise RuntimeError(f"only {len(pics)} event pictures found")
    n_beats = 16 + 1 + len(pics) * HOLD
    seconds = beats[n_beats] + 4.2   # finale: fireworks, flash, then 2026 held long enough to read
    fw = fireworks_frames(work, 7.0, 210)
    own = os.path.join(work, "own.wav")
    latin_track(own, seconds, bpm=bpm if 90 <= bpm <= 140 else 128, offset=beats[0] % (60 / bpm))  # on the video's beat grid
    outs = {"youtube": os.path.join(work, "recap-2026.mp4")}
    _, marks = render(pics, beats, seconds, outs["youtube"], own, fw)
    if song:   # owner's preview only: same video with the Instagram sound, never uploaded anywhere public
        outs["ig_preview"] = os.path.join(work, "recap-2026-instagram-sound-preview.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", outs["youtube"], "-i", song, "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", "-shortest", outs["ig_preview"]], check=True)
    json.dump({"bpm": bpm, "seconds": seconds, "marks": marks, "beats": beats[:8], "events": [p["date"] + " " + p["label"] for p in pics]},
              open(os.path.join(work, "recap.json"), "w"), indent=1)
    outs["silent"] = os.path.join(work, "recap-2026-silent.mp4")   # for adding the trending sound by hand in an app
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", outs["youtube"], "-c:v", "copy", "-an", outs["silent"]], check=True)
    sheet = os.path.join(work, "recap-frames.jpg")
    ts = [round(seconds * f, 2) for f in (0.06, 0.15, 0.23, 0.3, 0.4, 0.5, 0.62, 0.75, 0.88, 0.97)]
    tiles = []
    for i, t in enumerate(ts):
        fp = os.path.join(work, f"sheet{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", outs["youtube"], "-frames:v", "1",
                        "-vf", "scale=216:384", fp], check=False)
        if os.path.exists(fp):
            tiles.append(Image.open(fp))
    if tiles:
        sh = Image.new("RGB", (216 * 5, 384 * 2))
        for i, im in enumerate(tiles):
            sh.paste(im, (216 * (i % 5), 384 * (i // 5)))
        sh.save(sheet, quality=88)
    if os.environ.get("GITHUB_TOKEN"):   # our own music only: safe to share by link
        from . import gh
        tag = f"recap-{os.environ.get('GITHUB_RUN_ID', 'local')}"
        _, url = gh.create_release_with_asset(tag, "2026 recap v2 (not posted)", "Slower words, cuts on the beat. Our own music.", outs["youtube"])
        log("RECAP SAMPLE:", url)
        if tiles:
            _, surl = gh.create_release_with_asset(tag + "-frames", "2026 recap frames", "Contact sheet.", sheet)
            log("RECAP FRAMES:", surl)
        _, qurl = gh.create_release_with_asset(tag + "-silent", "2026 recap, no sound", "For adding the sound in the app.", outs["silent"])
        log("RECAP SILENT:", qurl)
    log("Recap files:", outs)
    return outs
