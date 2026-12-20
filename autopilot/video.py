"""Assemble a vertical Short: stock clips + voiceover + music + word-by-word captions."""
import glob
import math
import os
import random
import re
import subprocess

from .common import ROOT, log
from .tts import duration

CLIP_SECONDS = 3.2  # fast cuts keep retention up


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd[:6])}...\n{p.stderr[-1500:]}")


def _ts(t):
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _clean(w):
    return re.sub(r"[{}\\]", "", w).upper()


def write_ass(words, path, cfg, total):
    v = cfg["video"]
    W, H = v["width"], v["height"]
    font, size = v.get("font_name", "Inter Black"), v.get("font_size", 92)
    base, hi = v.get("caption_color", "&H00FFFFFF"), v.get("highlight_color", "&H0000E1FF")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{base},{base},&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,7,3,5,80,80,0

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    # group into chunks of up to 3 words, break at sentence ends
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) == 3 or re.search(r"[.!?]$", w["word"]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    pos = f"{{\\pos({W // 2},{int(H * 0.62)})}}"
    for ci, chunk in enumerate(chunks):
        chunk_end = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else min(total, chunk[-1]["end"] + 0.4)
        for wi, w in enumerate(chunk):
            start = w["start"]
            end = chunk[wi + 1]["start"] if wi + 1 < len(chunk) else chunk_end
            parts = []
            for wj, x in enumerate(chunk):
                t = _clean(x["word"])
                parts.append(f"{{\\c{hi}\\fscx110\\fscy110}}{t}{{\\c{base}\\fscx100\\fscy100}}" if wj == wi else t)
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{pos}{' '.join(parts)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(lines) + "\n")


def _normalize_clip(src, dst, seconds, cfg):
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], v["fps"]
    if src.lower().endswith((".jpg", ".jpeg", ".png")):
        # still image: cover the frame at 115% and pan slowly across it
        vf = (f"scale={int(W * 1.15)}:{int(H * 1.15)}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H}:x='(iw-{W})*t/{seconds:.3f}':y='(ih-{H})/2',fps={fps},setsar=1,format=yuv420p")
        _run(["ffmpeg", "-y", "-loop", "1", "-i", src, "-t", f"{seconds:.3f}", "-vf", vf,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", dst])
        return
    src_len = duration(src)
    start = random.uniform(0, max(0.0, src_len - seconds - 0.2)) if src_len > seconds + 0.5 else 0
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"fps={fps},setsar=1,format=yuv420p")
    # loop short clips so they fill the slot
    _run(["ffmpeg", "-y", "-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", src, "-t", f"{seconds:.3f}",
          "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", dst])


def _fallback_background(dst, seconds, cfg):
    v = cfg["video"]
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i",
          f"gradients=s={v['width']}x{v['height']}:r={v['fps']}:speed=0.01:c0=0x0f172a:c1=0x312e81:c2=0x1e1b4b:nb_colors=3:d={seconds:.2f}",
          "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", dst])


def render(audio_path, words, clips, cfg, workdir, out_path):
    total = duration(audio_path) + 0.4
    n = max(1, math.ceil(total / CLIP_SECONDS))
    seg = total / n
    parts = []
    usable = [c["path"] for c in clips if c.get("path")]
    for i in range(n):
        dst = os.path.join(workdir, f"seg{i:02d}.mp4")
        if usable:
            try:
                _normalize_clip(usable[i % len(usable)], dst, seg, cfg)
            except RuntimeError as e:
                log("Clip failed, using background:", str(e)[-200:])
                _fallback_background(dst, seg, cfg)
        else:
            _fallback_background(dst, seg, cfg)
        parts.append(dst)
    listfile = os.path.join(workdir, "concat.txt")
    with open(listfile, "w") as f:
        f.writelines(f"file '{os.path.abspath(p)}'\n" for p in parts)
    bg = os.path.join(workdir, "bg.mp4")
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", listfile, "-c", "copy", bg])

    ass = os.path.join(workdir, "captions.ass")
    write_ass(words, ass, cfg, total)
    music = sorted(glob.glob(str(ROOT / "assets" / "music" / "*.mp3")))
    vol = cfg["video"].get("music_volume", 0.12)
    cmd = ["ffmpeg", "-y", "-i", bg, "-i", audio_path]
    if music:
        cmd += ["-stream_loop", "-1", "-i", random.choice(music)]
        afilter = (f"[1:a]aresample=48000,apad=pad_dur=0.4[v];[2:a]aresample=48000,volume={vol}[m];"
                   f"[v][m]amix=inputs=2:duration=first:dropout_transition=0,"
                   f"afade=t=out:st={total - 0.6:.2f}:d=0.6[a]")
    else:
        afilter = "[1:a]aresample=48000,apad=pad_dur=0.4[a]"
    ass_esc = ass.replace("\\", "/").replace(":", "\\:")
    cmd += ["-filter_complex", f"[0:v]subtitles='{ass_esc}'[vo];{afilter}",
            "-map", "[vo]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", str(cfg["video"]["fps"]),
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out_path]
    _run(cmd)
    log(f"Rendered {out_path} ({total:.1f}s, {os.path.getsize(out_path) / 1e6:.1f} MB)")
    return total
