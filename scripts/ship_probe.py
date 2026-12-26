import os, sys, pathlib
sys.path.insert(0, ".")
from autopilot.common import http
key = os.environ["PIXABAY_API_KEY"]; pathlib.Path("probe").mkdir(exist_ok=True)
for vid in [230432, 145735, 180527, 159087, 236105]:
    h = http("GET", "https://pixabay.com/api/videos/", params={"key": key, "id": vid}).json()["hits"][0]
    v = h["videos"]; print(vid, h["duration"], {k: (v[k].get("width"), v[k].get("height")) for k in v})
    for k, t in enumerate(["thumbnail"]):
        u = (v.get("medium") or {}).get("thumbnail")
        r = http("GET", u); open(f"probe/v{vid}.jpg", "wb").write(r.content)
