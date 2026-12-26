"""One-off: find sharp NASA pictures for quick-post topic options; save small previews."""
import io, sys, pathlib
sys.path.insert(0, ".")
from autopilot.common import http
from PIL import Image
Q = ["Crew Dragon docking space station", "aurora from space station", "Juno Great Red Spot",
     "solar flare Solar Dynamics Observatory", "Pillars of Creation Webb", "comet space station astronaut photo",
     "Carina Nebula Webb cliffs", "space station Earth night city lights"]
pathlib.Path("probe").mkdir(exist_ok=True)
for qi, q in enumerate(Q):
    r = http("GET", "https://images-api.nasa.gov/search", params={"q": q, "media_type": "image", "page_size": 8})
    items = r.json().get("collection", {}).get("items", [])[:6] if r.status_code == 200 else []
    print("##", q, len(items))
    for k, it in enumerate(items):
        d = it["data"][0]; nid = d["nasa_id"]
        a = http("GET", f"https://images-api.nasa.gov/asset/{nid}", timeout=30)
        files = [i["href"].replace("http://", "https://").replace(" ", "%20") for i in a.json().get("collection", {}).get("items", [])] if a.status_code == 200 else []
        orig = next((f for f in files if f.lower().endswith(("~orig.jpg", "~orig.png", "~orig.tif"))), None)
        size = None
        if orig and not orig.lower().endswith(".tif"):
            try:
                b = http("GET", orig, timeout=60).content; im = Image.open(io.BytesIO(b)); size = im.size
                im.convert("RGB").thumbnail((360, 360)); im.convert("RGB").resize((240, int(240 * im.size[1] / im.size[0]))).save(f"probe/n{qi}_{k}.jpg")
            except Exception as e:
                size = str(e)[:40]
        print(f"   n{qi}_{k} {nid} | {size} | {d.get('title','')[:90]} | {d.get('date_created','')[:10]} | {d.get('description','')[:160]}")
