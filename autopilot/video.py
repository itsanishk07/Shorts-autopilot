"""Assemble a vertical Short in a documentary style:
shots cut on the narration's beats, smooth camera moves on stills, a film grade, minimal
word-synced captions with gold keywords, on-screen labels for key numbers, an original
ambient score that ducks under the voice, an impact under the hook and whooshes on cuts."""
import glob
import math
import os
import random
import re
import subprocess

from . import sound
from .common import ROOT, log
from .tts import duration

MAX_SHOT = 2.7     # seconds; documentary Shorts cut every 1.5-3 s
CLIP_SECONDS = 2.4  # kept for older callers


def _run(cmd, stdin=None):
    p = subprocess.run(cmd, capture_output=True, input=stdin)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(map(str, cmd[:6]))}...\n{p.stderr.decode(errors='ignore')[-1500:]}")


def _ts(t):
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


# ------------------------------------------------------------------ timing
def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def beat_times(beats, words, total):
    """Start/end time of every beat, found by walking the TTS word timings."""
    counts = [len(b["text"].split()) for b in beats]
    n_words = max(1, len(words))
    scale = n_words / max(1, sum(counts))
    starts, acc = [], 0
    for c in counts:
        idx = min(n_words - 1, int(round(acc * scale)))
        starts.append(0.0 if not starts else words[idx]["start"] if words else acc / sum(counts) * total)
        acc += c
    ends = starts[1:] + [total]
    return [(s, max(e, s + 0.4)) for s, e in zip(starts, ends)]


def shots_for(times):
    """How many shots each beat gets so no shot is longer than MAX_SHOT."""
    return [max(1, min(3, math.ceil((e - s) / MAX_SHOT))) for s, e in times]


# ------------------------------------------------------------------ shots
def _ease(x):
    return x * x * (3 - 2 * x)


def _still_shot(src, dst, seconds, cfg, move):
    """Smooth sub-pixel Ken Burns move on a still, rendered with Pillow and piped to ffmpeg."""
    from PIL import Image, ImageEnhance
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    im = Image.open(src).convert("RGB")
    # cover the frame with 25% headroom for movement
    k = max(W * 1.25 / im.width, H * 1.25 / im.height)
    im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    im = ImageEnhance.Contrast(im).enhance(1.04)
    n = max(1, int(round(seconds * fps)))
    # always a slow push-in, never zooming back out: alternating in/out shots read as a pumping
    # "forward and back" motion. The sideways drift keeps one direction for the whole video.
    # Constant-speed push-in straight to the centre: no easing (easing slows to a stop at every
    # cut, which reads as "pumping"), no sideways drift (alternating drift read as back-and-forth).
    rate = 0.008 * seconds                     # about 0.8% zoom per second, capped
    z0, z1 = 1.0, 1.0 + min(0.04, rate)
    dx = 0.0
    dy = 0.0
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                          "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset",
                          "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", dst], stdin=subprocess.PIPE)
    for f in range(n):
        x = f / max(1, n - 1)
        z = z0 + (z1 - z0) * x
        cw, ch = W * 1.2 / z, H * 1.2 / z          # visible window in resized-source pixels
        cx = im.width / 2 + dx * im.width * (x - 0.5)
        cy = im.height / 2 + dy * im.height * (x - 0.5)
        cx = min(max(cx, cw / 2), im.width - cw / 2)
        cy = min(max(cy, ch / 2), im.height - ch / 2)
        frame = im.transform((W, H), Image.EXTENT, (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2),
                             Image.BICUBIC)
        p.stdin.write(frame.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding a still shot")


def _video_shot(src, dst, seconds, cfg, move, offset=None):
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    src_len = duration(src)
    if offset is None:
        # skip slates/titles at the start and credits at the end
        lo, hi = src_len * 0.15, max(src_len * 0.15, src_len * 0.85 - seconds)
        offset = random.uniform(lo, hi) if src_len > seconds + 1 else 0
    zoom = 1.0
    vf = (f"scale={int(W * zoom)}:{int(H * zoom)}:force_original_aspect_ratio=increase,"
          f"crop={W}:{H},fps={fps},setsar=1,format=yuv420p")
    _run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-ss", f"{offset:.2f}", "-i", src,
          "-t", f"{seconds:.3f}", "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", dst])


def _card_image(path, W, H, seed):
    """On-brand backdrop for beats with no fitting footage: deep space, faint stars and the
    eclipse ring, so the on-screen label and captions carry the shot."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    rng = np.random.default_rng(seed)
    w, h = int(W * 1.3), int(H * 1.3)
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = w * rng.uniform(0.35, 0.65), h * rng.uniform(0.38, 0.5)
    r = np.hypot(xx - cx, yy - cy) / max(w, h)
    base = np.stack([8 + 18 * np.exp(-r * 4), 8 + 12 * np.exp(-r * 4), 12 + 6 * np.exp(-r * 4)], -1)
    im = Image.fromarray(base.clip(0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    for _ in range(int(w * h / 9000)):
        x, y, s = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(0.6, 2.4)
        b = int(rng.uniform(90, 255))
        d.ellipse((x, y, x + s, y + s), fill=(b, b, int(b * 0.92)))
    ring = Image.new("RGB", (w, h))
    rd = ImageDraw.Draw(ring)
    R = w * 0.22
    rd.ellipse((cx - R, cy - R, cx + R, cy + R), outline=(242, 183, 102), width=int(w * 0.012))
    glow = np.asarray(ring.filter(ImageFilter.GaussianBlur(w * 0.03)), dtype="float32")
    sharp = np.asarray(ring.filter(ImageFilter.GaussianBlur(2)), dtype="float32")
    im = Image.fromarray(np.clip(np.asarray(im, dtype="float32") + glow * 1.6 + sharp * 0.8, 0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    d.ellipse((cx - R * 0.97, cy - R * 0.97, cx + R * 0.97, cy + R * 0.97), fill=(4, 4, 7))
    im.save(path, quality=95)
    return path


def _fallback_shot(dst, seconds, cfg, move=0):
    v = cfg["video"]
    img = _card_image(dst + ".jpg", v["width"], v["height"], random.randrange(1 << 30))
    _still_shot(img, dst, seconds, cfg, move)


def _make_shot(clip, dst, seconds, cfg, move, part=0):
    try:
        if clip is None:
            raise RuntimeError("no clip")
        if clip.get("kind") == "image" or clip["path"].lower().endswith((".jpg", ".jpeg", ".png")):
            _still_shot(clip["path"], dst, seconds, cfg, move)
        else:
            off = None
            if part:  # second use of the same clip: show a later moment
                L = duration(clip["path"])
                off = (L * (0.3 + 0.25 * part)) % max(0.1, L - seconds) if L > seconds + 1 else 0
            _video_shot(clip["path"], dst, seconds, cfg, move, off)
    except Exception as e:  # noqa: BLE001
        if clip is not None:
            log("Shot failed, using a title-card shot:", str(e)[-200:])
        _fallback_shot(dst, seconds, cfg, move)


# ------------------------------------------------------------------ captions
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H64000000,&H8C000000,-1,0,0,0,100,100,0,0,1,2.2,3,5,90,90,0,1
Style: Kick,{font},{ksize},&H00FFFFFF,&H00FFFFFF,&H78000000,&H96000000,0,0,0,0,100,100,14,0,1,1.2,2,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

KEY_RE = re.compile(r"^[\d.,%]+\w*$|^\d")


def _esc(w):
    return re.sub(r"[{}\\]", "", w)


def write_ass(words, path, cfg, total, beats=None, times=None):
    v = cfg["video"]
    W, H = v["width"], v["height"]
    font, size = v.get("font_name", "Inter Display"), int(v.get("font_size", 82))
    gold = v.get("accent_color", "&H0066B7F2")
    lines = []
    # keywords to colour: numbers, plus words that appear in any kicker
    kick_words = {_norm(w) for b in (beats or []) for w in b.get("kicker", "").split() if len(_norm(w)) > 2}

    chunks, cur = [], []
    for w in words:
        cur.append(w)
        chars = sum(len(x["word"]) + 1 for x in cur)
        if len(cur) == 3 or chars > 16 or re.search(r"[.!?,;:]$", w["word"]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    y = int(H * float(v.get("caption_y", 0.72)))   # a little lower than centre, above the app's buttons
    for ci, chunk in enumerate(chunks):
        nxt = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else total
        chunk_end = min(nxt, chunk[-1]["end"] + 0.6)
        for wi, w in enumerate(chunk):
            start = w["start"]
            end = chunk[wi + 1]["start"] if wi + 1 < len(chunk) else chunk_end
            if end <= start:
                continue
            parts = []
            for wj, x in enumerate(chunk):
                t = _esc(x["word"])
                is_key = KEY_RE.match(t) or _norm(t) in kick_words
                colour = gold if is_key else "&H00FFFFFF"
                alpha = "&H00&" if wj <= wi else "&H80&"      # spoken words solid, upcoming dimmed
                parts.append(f"{{\\1c{colour}\\1a{alpha}}}{t}")
            anim = "\\fscx88\\fscy88\\t(0,110,\\fscx100\\fscy100)" if wi == 0 else ""
            lines.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{{\\pos({W // 2},{y}){anim}\\blur0.6}}"
                         + " ".join(parts))
    # kicker labels: small, wide-tracked, upper third, with a thin gold rule underneath
    for b, (s, e) in zip(beats or [], times or []):
        k = _esc(b.get("kicker", "")).upper().strip()
        if not k:
            continue
        s2, e2 = s + 0.05, max(e - 0.05, s + 1.0)
        ky = int(H * 0.23)
        lines.append(f"Dialogue: 2,{_ts(s2)},{_ts(e2)},Kick,,0,0,0,,{{\\pos({W // 2},{ky})\\fad(180,180)"
                     f"\\blur0.4\\fscx96\\t(0,600,\\fscx100)}}{k}")
        lines.append(f"Dialogue: 2,{_ts(s2)},{_ts(e2)},Kick,,0,0,0,,{{\\pos({W // 2 - 45},{ky + 58})\\fad(180,180)"
                     f"\\an7\\bord0\\shad0\\1c{gold}\\p1}}m 0 0 l 90 0 l 90 4 l 0 4{{\\p0}}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(HEADER.format(W=W, H=H, font=font, size=size, ksize=int(size * 0.8)) + "\n".join(lines) + "\n")


# ------------------------------------------------------------------ render
def render(audio_path, words, clips, cfg, workdir, out_path, beats=None, music_style=None):
    """clips: list (per beat) of lists of clip dicts, as returned by footage.find_for_beats.
    Older callers may pass a flat list of clips without beats."""
    v = cfg["video"]
    voice_len = duration(audio_path)
    total = voice_len + 0.5
    if not beats:
        flat = [c for c in clips if c.get("path")] if clips and isinstance(clips[0], dict) else []
        sents = re.split(r"(?<=[.!?])\s+", " ".join(w["word"] for w in words))
        beats = [{"text": s} for s in sents if s.strip()] or [{"text": " ".join(w["word"] for w in words)}]
        clips = [[flat[i % len(flat)]] if flat else [] for i in range(len(beats))]
    times = beat_times(beats, words, total)
    nshots = shots_for(times)

    parts, cuts, move = [], [], random.randint(0, 1)
    for bi, ((s, e), n) in enumerate(zip(times, nshots)):
        pool = clips[bi] if bi < len(clips) else []
        seg = (e - s) / n
        for k in range(n):
            clip = pool[k % len(pool)] if pool else None
            dst = os.path.join(workdir, f"shot{bi:02d}_{k}.mp4")
            _make_shot(clip, dst, seg, cfg, move, part=(k // max(1, len(pool))) if pool else 0)
            move += 1
            parts.append(dst)
        if bi > 0:
            cuts.append(s)

    listfile = os.path.join(workdir, "concat.txt")
    with open(listfile, "w") as f:
        f.writelines(f"file '{os.path.abspath(p)}'\n" for p in parts)
    bg = os.path.join(workdir, "bg.mp4")
    _run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listfile,
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-r", str(v["fps"]), "-pix_fmt", "yuv420p", bg])

    ass = os.path.join(workdir, "captions.ass")
    write_ass(words, ass, cfg, total, beats, times)

    music_files = sorted(glob.glob(str(ROOT / "assets" / "music" / "*.mp3")))
    music = random.choice(music_files) if music_files else sound.ambient_score(
        os.path.join(workdir, "score.wav"), total, mood=(music_style or {}).get("mood", "wonder"),
        bpm=(music_style or {}).get("bpm", 80), pulse=bool((music_style or {}).get("pulse")))
    sfx = sound.sfx_track(os.path.join(workdir, "sfx.wav"), total, cuts)
    mvol, svol = v.get("music_volume", 0.22), v.get("sfx_volume", 0.55)

    ass_esc = ass.replace("\\", "/").replace(":", "\\:")
    vfilter = ("[0:v]eq=contrast=1.06:saturation=0.92:gamma=0.98,"
               "colorbalance=rs=-0.02:bs=0.03:rh=0.03:bh=-0.02,"
               "vignette=angle=PI/4.5,noise=alls=5:allf=t,"
               f"subtitles='{ass_esc}'[vo]")
    afilter = (
        "[1:a]aresample=48000,highpass=f=70,equalizer=f=180:t=q:w=1:g=2,equalizer=f=3200:t=q:w=1.2:g=2.5,"
        "acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=3,apad=pad_dur=0.5,"
        "asplit=2[vox][key];"
        f"[2:a]aresample=48000,volume={mvol}[mus];"
        "[mus][key]sidechaincompress=threshold=0.03:ratio=5:attack=30:release=500[duck];"
        f"[3:a]aresample=48000,volume={svol}[fx];"
        "[vox][duck][fx]amix=inputs=3:duration=first:normalize=0,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", bg, "-i", audio_path]
    cmd += (["-stream_loop", "-1", "-i", music] if music_files else ["-i", music])
    cmd += ["-i", sfx, "-filter_complex", f"{vfilter};{afilter}",
            "-map", "[vo]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "10M", "-bufsize", "20M", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", str(v["fps"]),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out_path]
    _run(cmd)
    log(f"Rendered {out_path} ({total:.1f}s, {len(parts)} shots, {os.path.getsize(out_path) / 1e6:.1f} MB)")
    return total
