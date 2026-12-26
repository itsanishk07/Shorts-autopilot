"""One-off: list free-licensed ship pictures on Commons and moving clips on Pixabay/NASA."""
import json, os, re, sys
sys.path.insert(0, ".")
from autopilot.common import http
Q = ["Star Trek Enterprise model Smithsonian", "Enterprise NCC-1701 studio model", "Enterprise-D model",
     "Star Trek starship model exhibition", "Space Shuttle Enterprise Star Trek cast",
     "Millennium Falcon Galaxy's Edge", "Millennium Falcon replica", "Millennium Falcon model",
     "Star Wars X-wing life size", "Death Star model", "Star Destroyer model",
     "Stargate SG-1 prop", "Stargate replica", "Stargate prop exhibition", "Stargate SG-1 Prometheus",
     "tractor beam", "optical tweezers", "acoustic levitation", "gravity tractor asteroid"]
out = {}
for q in Q:
    r = http("GET", "https://commons.wikimedia.org/w/api.php",
             headers={"User-Agent": "ShortsAutopilot/1.0 (open-source video bot)"},
             params={"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                     "gsrsearch": f"{q} filetype:bitmap", "gsrlimit": 15, "prop": "imageinfo",
                     "iiprop": "url|size|extmetadata", "iiurlwidth": 1600})
    rows = []
    if r.status_code != 200 or not r.text.startswith("{"):
        print("Commons", q, r.status_code, r.text[:300]); out["commons: " + q] = []; continue
    for p in sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        i = (p.get("imageinfo") or [{}])[0]; m = i.get("extmetadata", {})
        rows.append({"title": p["title"], "lic": (m.get("LicenseShortName") or {}).get("value"),
                     "w": i.get("width"), "h": i.get("height"), "url": i.get("thumburl") or i.get("url"),
                     "artist": re.sub(r"<[^>]+>", "", (m.get("Artist") or {}).get("value", ""))[:50]})
    out["commons: " + q] = rows
key = os.environ.get("PIXABAY_API_KEY")
for q in ["spaceship", "spacecraft", "space station", "laser beam", "asteroid", "starship", "sci-fi ship", "levitation"]:
    r = http("GET", "https://pixabay.com/api/videos/", params={"key": key, "q": q, "per_page": 15, "safesearch": "true"})
    out["pixabay: " + q] = [{"id": h["id"], "tags": h["tags"], "dur": h["duration"],
                             "url": (h["videos"].get("large") or h["videos"].get("medium") or {}).get("url"),
                             "thumb": (h["videos"].get("medium") or {}).get("thumbnail")} for h in r.json().get("hits", [])]
json.dump(out, open("probe.json", "w"), indent=1)
for k, v in out.items():
    print("##", k)
    for x in v[:12]:
        print("  ", json.dumps(x)[:300])
