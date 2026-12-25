"""Add this run's Claude/AI-image spend (state/usage-run.json) to main's state/usage.json and push it,
for workflows that don't commit their state to main (previews, idea scoring, one-off branches).
Safe to re-run: it pushes only when there is something to add, and retries if main moves."""
import json
import pathlib
import subprocess
import sys

RUN = pathlib.Path("state/usage-run.json")


def sh(*a, check=True):
    return subprocess.run(a, check=check, capture_output=True, text=True)


def main():
    if not RUN.exists():
        print("No Claude calls or AI images in this run.")
        return
    delta = json.loads(RUN.read_text(encoding="utf-8"))
    sh("git", "config", "user.name", "autopilot-bot")
    sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    for attempt in range(5):
        sh("git", "fetch", "-q", "origin", "main")
        sh("git", "checkout", "-q", "-f", "--detach", "origin/main")
        path = pathlib.Path("state/usage.json")
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for day, row in delta.items():
            cur = data.setdefault(day, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "images": 0})
            for k, v in row.items():
                cur[k] = round(cur.get(k, 0) + v, 4) if k == "usd" else cur.get(k, 0) + v
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(dict(sorted(data.items())[-120:]), indent=1), encoding="utf-8")
        sh("git", "add", str(path))
        sh("git", "commit", "-q", "-m", "Spend from a preview or one-off run")
        if sh("git", "push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            print("Added to main's spend:", json.dumps(delta))
            return
    sys.exit("Could not push the spend to main")


if __name__ == "__main__":
    main()
