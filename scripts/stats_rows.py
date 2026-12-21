"""Print daily platform totals (state/stats.json on main) as rows for the Growth desk's log
(data/desk/entries/<date>_<platform>). Revenue isn't available from the free APIs, so it is left out.

    python scripts/stats_rows.py [owner/repo]
"""
import base64
import json
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else "itsanishk07/Shorts-autopilot"
r = subprocess.run(["gh", "api", f"repos/{REPO}/contents/state/stats.json?ref=main"], capture_output=True, text=True)
data = json.loads(base64.b64decode(json.loads(r.stdout)["content"])) if r.returncode == 0 else {}
rows = [{"id": f"{day}_{plat}", "date": day, "platform": plat, **vals}
        for day, snap in sorted(data.items()) for plat, vals in snap.items()]
print(json.dumps(rows, indent=1))
