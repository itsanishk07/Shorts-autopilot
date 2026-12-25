"""One-off (Dec 25): replace the white first shot of issue 50 with the boot-print shot, re-drawing
the opening captions in the same style, then publish the fixed copy and point the issue at it."""
import subprocess, sys
import numpy as np
from PIL import Image, ImageFilter
sys.path.insert(0, ".")
from autopilot import gh
from autopilot.common import http

N = 50
issue = gh.get_issue(N)
meta = gh.read_meta(issue)
old = meta["video_url"]
r = http("GET", old, stream=True, timeout=300)
with open("/tmp/v.mp4", "wb") as f:
    for c in r.iter_content(1 << 20):
        f.write(c)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "1.45", "-i", "/tmp/v.mp4", "-frames:v", "1", "/tmp/b.png"], check=True)
b = np.asarray(Image.open("/tmp/b.png").convert("RGB")).astype(np.float32)
y0, y1 = 1270, 1490
h = y1 - y0
src = b[y0 - h:y0][::-1].copy()
a = np.ones(h); f = 40; a[:f] = np.linspace(0, 1, f); a[-f:] = np.linspace(1, 0, f)
b[y0:y1] = src * a[:, None, None] + b[y0:y1] * (1 - a[:, None, None])
img = Image.fromarray(b.clip(0, 255).astype(np.uint8))
img.paste(img.crop((0, y0, 1080, y1)).filter(ImageFilter.GaussianBlur(3)), (0, y0))
img.save("/tmp/bootclean.png")
fc = ("[0:v]scale=1188:2112,zoompan=z='1.0+0.03*on/42':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s=1080x1920:fps=30,"
      "ass=scripts/oneoff/moon-open.ass,format=yuv420p,setsar=1[a];"
      "[1:v]trim=start=1.4,setpts=PTS-STARTPTS,format=yuv420p,setsar=1[b];[a][b]concat=n=2:v=1:a=0[v]")
out = "out-moon-dust-fixed.mp4"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "30", "-t", "1.4", "-i", "/tmp/bootclean.png",
                "-i", "/tmp/v.mp4", "-filter_complex", fc, "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "medium",
                "-crf", "18", "-c:a", "copy", "-movflags", "+faststart", out], check=True)
tag = meta["tag"] + "-fix"
res = gh.create_release_with_asset(tag, meta["title"] + " (fixed opening)", "Opening shot fixed.", out)
url = res[1] if isinstance(res, tuple) else res
meta["video_url"], meta["tag"] = url, tag
body = issue["body"].replace(old, url)
gh.update_issue(N, body=gh.write_meta(body, meta))
print("fixed:", url)
