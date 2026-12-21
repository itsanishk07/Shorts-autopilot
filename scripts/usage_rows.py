"""Print daily spend (state/usage.json on main) as JSON rows for the Growth desk dashboard.

    python scripts/usage_rows.py [owner/repo]
"""
import base64
import json
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else "itsanishk07/Shorts-autopilot"
r = subprocess.run(["gh", "api", f"repos/{REPO}/contents/state/usage.json?ref=main"], capture_output=True, text=True)
data = json.loads(base64.b64decode(json.loads(r.stdout)["content"])) if r.returncode == 0 else {}
print(json.dumps([{"id": day, "date": day, **row} for day, row in sorted(data.items())], indent=1))
