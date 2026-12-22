"""Minimal GitHub REST helpers (issues are the approval inbox, releases hold the videos)."""
import json
import os
import re

from .common import env, http

API = "https://api.github.com"
META_RE = re.compile(r"<!-- autopilot:(.*?) -->", re.S)


def repo():
    return env("GITHUB_REPOSITORY")


def _h():
    return {"Authorization": f"Bearer {env('GITHUB_TOKEN')}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


def call(method, path, **kw):
    url = path if path.startswith("http") else f"{API}{path}"
    r = http(method, url, headers={**_h(), **kw.pop("headers", {})}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"GitHub {method} {path} -> {r.status_code}: {r.text[:300]}")
    return r.json() if r.text else {}


def ensure_labels():
    wanted = {"video": "1d76db", "pending-review": "fbca04", "approved": "0e8a16",
              "posted": "5319e7", "replies": "c5def5", "failed": "d93f0b", "quick": "f9d0c4"}
    have = {l["name"] for l in call("GET", f"/repos/{repo()}/labels?per_page=100")}
    for name, color in wanted.items():
        if name not in have:
            call("POST", f"/repos/{repo()}/labels", json={"name": name, "color": color})


def create_release_with_asset(tag, name, body, file_path):
    rel = call("POST", f"/repos/{repo()}/releases",
               json={"tag_name": tag, "name": name, "body": body, "prerelease": True,
                     "make_latest": "false"})
    upload = rel["upload_url"].split("{")[0]
    with open(file_path, "rb") as f:
        asset = call("POST", f"{upload}?name={os.path.basename(file_path)}",
                     headers={"Content-Type": "video/mp4"}, data=f, timeout=600)
    return rel, asset["browser_download_url"]


def delete_release(tag):
    try:
        rel = call("GET", f"/repos/{repo()}/releases/tags/{tag}")
        call("DELETE", f"/repos/{repo()}/releases/{rel['id']}")
        call("DELETE", f"/repos/{repo()}/git/refs/tags/{tag}")
    except RuntimeError:
        pass


def create_issue(title, body, labels):
    return call("POST", f"/repos/{repo()}/issues", json={"title": title, "body": body, "labels": labels})


def get_issue(number):
    return call("GET", f"/repos/{repo()}/issues/{number}")


def update_issue(number, **fields):
    return call("PATCH", f"/repos/{repo()}/issues/{number}", json=fields)


def comment(number, text):
    return call("POST", f"/repos/{repo()}/issues/{number}/comments", json={"body": text})


def add_labels(number, labels):
    call("POST", f"/repos/{repo()}/issues/{number}/labels", json={"labels": labels})


def remove_label(number, label):
    try:
        call("DELETE", f"/repos/{repo()}/issues/{number}/labels/{label}")
    except RuntimeError:
        pass


def open_issues(labels):
    return call("GET", f"/repos/{repo()}/issues?state=open&labels={','.join(labels)}"
                       f"&sort=created&direction=asc&per_page=100")


def read_meta(issue):
    m = META_RE.search(issue.get("body") or "")
    return json.loads(m.group(1)) if m else {}


def write_meta(body, meta):
    blob = "<!-- autopilot:" + json.dumps(meta, ensure_ascii=False).replace("-->", "--\\u003e") + " -->"
    return META_RE.sub(lambda _: blob, body) if META_RE.search(body) else body + "\n\n" + blob


def ensure_label(name, color):
    have = {l["name"] for l in call("GET", f"/repos/{repo()}/labels?per_page=100")}
    if name not in have:
        call("POST", f"/repos/{repo()}/labels", json={"name": name, "color": color})


def comments(number, limit=100):
    return call("GET", f"/repos/{repo()}/issues/{number}/comments?per_page={limit}")
