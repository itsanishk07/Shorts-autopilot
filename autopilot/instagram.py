"""Instagram Reels publishing + comment replies (Instagram API with Instagram Login)."""
import time

from .common import env, http, log

BASE = "https://graph.instagram.com"


def _tok():
    return env("INSTAGRAM_ACCESS_TOKEN")


def _check(r, what):
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram {what} failed {r.status_code}: {r.text[:400]}")
    return r.json()


def user_id():
    return _check(http("GET", f"{BASE}/me", params={"fields": "user_id,username", "access_token": _tok()}),
                  "me")["user_id"]


def publish_reel(video_url, caption):
    uid = user_id()
    c = _check(http("POST", f"{BASE}/{uid}/media",
                    data={"media_type": "REELS", "video_url": video_url, "caption": caption[:2200],
                          "share_to_feed": "true", "access_token": _tok()}), "create container")
    cid = c["id"]
    for _ in range(60):  # up to ~10 min
        time.sleep(10)
        s = _check(http("GET", f"{BASE}/{cid}", params={"fields": "status_code,status", "access_token": _tok()}),
                   "status")
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing error: {s}")
    else:
        raise RuntimeError("Instagram processing timed out")
    p = _check(http("POST", f"{BASE}/{uid}/media_publish", data={"creation_id": cid, "access_token": _tok()}),
               "publish")
    link = _check(http("GET", f"{BASE}/{p['id']}", params={"fields": "permalink", "access_token": _tok()}),
                  "permalink").get("permalink", "")
    log("Instagram reel published:", link)
    return link


def new_comments(seen):
    uid = user_id()
    me = _check(http("GET", f"{BASE}/me", params={"fields": "username", "access_token": _tok()}), "me")["username"]
    media = _check(http("GET", f"{BASE}/{uid}/media",
                        params={"fields": "id,caption,comments_count", "limit": 15, "access_token": _tok()}),
                   "media").get("data", [])
    out = []
    for m in media:
        if not m.get("comments_count"):
            continue
        cs = _check(http("GET", f"{BASE}/{m['id']}/comments",
                         params={"fields": "id,text,username,replies{username}", "limit": 50,
                                 "access_token": _tok()}), "comments").get("data", [])
        for c in cs:
            if f"ig:{c['id']}" in seen or c.get("username") == me:
                continue
            if any(r.get("username") == me for r in c.get("replies", {}).get("data", [])):
                continue
            out.append({"id": f"ig:{c['id']}", "platform": "Instagram", "author": c.get("username", ""),
                        "text": c.get("text", "")[:500], "video_title": (m.get("caption") or "")[:80]})
    return out


def reply(comment_id, text):
    _check(http("POST", f"{BASE}/{comment_id}/replies", data={"message": text, "access_token": _tok()}), "reply")


def refresh_token():
    r = _check(http("GET", f"{BASE}/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": _tok()}), "refresh")
    return r["access_token"], r.get("expires_in")
