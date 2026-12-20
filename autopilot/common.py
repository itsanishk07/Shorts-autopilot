import json
import os
import pathlib
import time

import requests
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "state.json"
OUT = ROOT / "out"


def load_config():
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"used_topics": [], "seen_comments": [], "pending_replies": {}}


def save_state(state):
    state["used_topics"] = state.get("used_topics", [])[-300:]
    state["seen_comments"] = state.get("seen_comments", [])[-3000:]
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def env(name, required=True, default=None):
    v = os.environ.get(name, default)
    if required and not v:
        raise SystemExit(f"Missing secret/env var: {name}. See SETUP.md.")
    return v


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


SESSION = requests.Session()
SESSION.headers["User-Agent"] = "shorts-autopilot/1.0 (+https://github.com)"


def http(method, url, retries=3, **kw):
    kw.setdefault("timeout", 60)
    last = None
    for i in range(retries):
        try:
            r = SESSION.request(method, url, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                last = r
                time.sleep(2 ** i * 3)
                continue
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(2 ** i * 3)
    if isinstance(last, requests.Response):
        return last
    raise last
