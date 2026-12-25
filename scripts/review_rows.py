"""Print the video review pages (GitHub issues labelled "video") from the last 7 days as JSON rows
for the Growth desk dashboard. Used by the scheduled Claude task that syncs the dashboard's
Approve / Reject buttons with GitHub. Needs the gh CLI, signed in.

    python scripts/review_rows.py [owner/repo]
"""
import datetime as dt
import json
import re
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else "itsanishk07/Shorts-autopilot"
META_RE = re.compile(r"<!-- autopilot:(.*?) -->", re.S)
since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
out = subprocess.run(["gh", "api", f"repos/{REPO}/issues?labels=video&state=all&since={since}&per_page=50"],
                     capture_output=True, text=True, check=True).stdout
rows = []
for i in json.loads(out):
    labels = {l["name"] for l in i.get("labels", [])}
    m = META_RE.search(i.get("body") or "")
    meta = json.loads(m.group(1)) if m else {}
    review = meta.get("review") or {}
    if not meta.get("review"):
        continue   # made before the agent team (no critic report): not shown on the dashboard
    if "replaced" in labels:
        continue   # being remade: the new version gets its own row
    if "posted" in labels:
        status = "posted"
    elif "failed" in labels:
        status = "failed"
    elif i["state"] == "closed":
        status = "rejected"
    elif "approved" in labels:
        status = "approved"
    else:
        status = "pending"
    script = meta.get("script") or ""
    rows.append({
        "id": f"issue-{i['number']}",
        "issue_number": i["number"],
        "issue_url": i["html_url"],
        "title": meta.get("title") or re.sub(r"^Review:\s*", "", i["title"]),
        "video_url": meta.get("video_url") or "",
        "seconds": meta.get("seconds"),
        "score": review.get("overall"),
        "note": review.get("note") or "",
        "hook": re.split(r"(?<=[.!?])\s", script.strip())[0][:160] if script else "",
        "made_at": i["created_at"],
        "status": status,
    })
print(json.dumps(rows, ensure_ascii=False, indent=1))
