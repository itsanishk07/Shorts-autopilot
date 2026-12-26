"""One-off: list free-licensed ship pictures on Commons and moving clips on Pixabay; save small previews."""
import json, os, re, sys, time, pathlib
sys.path.insert(0, ".")
from autopilot.common import http
UA = {"User-Agent": "ShortsAutopilot/1.0 (https://github.com/itsanishk07/Shorts-autopilot)"}
def api(params):
    for i in range(4):
        r = http("GET", "https://commons.wikimedia.org/w/api.php", headers=UA, params=params)
        if r.status_code == 200 and r.text.startswith("{"):
            return r.json()
        time.sleep(10 * (i + 1))
    return {}
Q = ["Star Trek Enterprise model Smithsonian", "Star Trek starship model exhibition", "Space Shuttle Enterprise Star Trek cast",
     "Millennium Falcon Galaxy's Edge", "Millennium Falcon replica", "Star Wars X-wing life size", "Death Star model",
     "Star Destroyer model", "Stargate SG-1 prop", "Stargate prop exhibition", "Star Wars exhibition starship", "Klingon Bird of Prey model"]
out = {}
for q in Q:
    time.sleep(4)
    d = api({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
             "gsrsearch": f"{q} filetype:bitmap", "gsrlimit": 12, "prop": "imageinfo", "iiprop": "url|size|extmetadata"})
    rows = []
    for p in sorted(d.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        i = (p.get("imageinfo") or [{}])[0]; m = i.get("extmetadata", {})
        rows.append({"title": p["title"], "lic": (m.get("LicenseShortName") or {}).get("value"), "w": i.get("width"), "h": i.get("height")})
    out[q] = rows
    print("##", q)
    for x in rows: print("  ", json.dumps(x)[:260])
want = ["File:USS Enterprise star ship filming model -Star Trek - The Next Generation - Star Trek- Exploring New Worlds Exhibit at the Henry Ford Museum, Dearborn, Michigan.jpg",
        "File:Model of 'Star Trek' NCC-1701 USS Enterprise Shuttle - Johnson Space Center - Houston - Texas - USA (20362351166).jpg",
        "File:Millennium Falcon 2.webp", "File:Millennium Falcon landed.webp", "File:Millennium Falcon.webp", "File:Millennium Falcon.jpg",
        "File:Stretton Under Fosse MMB 01 Stargate.jpg", "File:Enterprise D model.jpg", "File:Mandos del Ala-X.jpg"]
pathlib.Path("probe").mkdir(exist_ok=True)
for k, t in enumerate(want):
    time.sleep(3)
    d = api({"action": "query", "format": "json", "titles": t, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 640})
    for p in d.get("query", {}).get("pages", {}).values():
        i = (p.get("imageinfo") or [{}])[0]; m = i.get("extmetadata", {})
        desc = re.sub(r"<[^>]+>", " ", (m.get("ImageDescription") or {}).get("value", ""))[:300]
        print("@@", k, t, "|", (m.get("LicenseShortName") or {}).get("value"), "|", re.sub(r"<[^>]+>", "", (m.get("Artist") or {}).get("value", ""))[:60], "|", desc)
        if i.get("thumburl"):
            r = http("GET", i["thumburl"], headers=UA)
            if r.status_code == 200:
                ext = ".webp" if "webp" in i["thumburl"] else ".jpg"
                open(f"probe/{k}{ext}", "wb").write(r.content)
key = os.environ.get("PIXABAY_API_KEY")
print("pixabay key set:", bool(key))
for q in ["spaceship", "spacecraft", "space station", "laser", "asteroid", "space"]:
    r = http("GET", "https://pixabay.com/api/videos/", params={"key": key, "q": q, "per_page": 10, "safesearch": "true"})
    print("## pixabay", q, r.status_code, r.text[:150] if r.status_code != 200 else "")
    if r.status_code == 200:
        for h in r.json().get("hits", [])[:10]:
            print("   ", h["id"], h["duration"], h["tags"], (h["videos"].get("medium") or {}).get("thumbnail"))
