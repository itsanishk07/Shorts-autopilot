"""Instagram Reels publishing + comment replies.

Works with both token types Meta hands out:
- Facebook Login for Business / system-user tokens (start with "EAA"): graph.facebook.com,
  Instagram account found through the linked Facebook Page or INSTAGRAM_USER_ID.
- Instagram Login tokens (start with "IG"): graph.instagram.com.
"""
import os
import time

from .common import env, http, log

FB_VERSION = os.environ.get("META_GRAPH_VERSION", "v23.0")


def _tok():
    return env("INSTAGRAM_ACCESS_TOKEN").strip()


def _is_ig_login():
    return _tok().startswith("IG")


def base():
    return "https://graph.instagram.com" if _is_ig_login() else f"https://graph.facebook.com/{FB_VERSION}"


def _check(r, what):
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram {what} failed {r.status_code}: {r.text[:400]}")
    return r.json()


def _get(path, **params):
    return _check(http("GET", f"{base()}/{path}", params={**params, "access_token": _tok()}), path)


def _post(path, **data):
    return _check(http("POST", f"{base()}/{path}", data={**data, "access_token": _tok()}), path)


_UID = None


def user_id():
    """The Instagram professional account id to publish to."""
    global _UID
    if _UID:
        return _UID
    if os.environ.get("INSTAGRAM_USER_ID"):
        _UID = os.environ["INSTAGRAM_USER_ID"].strip()
    elif _is_ig_login():
        _UID = _get("me", fields="user_id")["user_id"]
    else:
        pages = _get("me/accounts", fields="name,instagram_business_account{id,username}", limit=50).get("data", [])
        linked = [p["instagram_business_account"] for p in pages if p.get("instagram_business_account")]
        if not linked:
            raise RuntimeError(
                "No Instagram account found through your Facebook Pages. Link @cosmicpocketdaily to the "
                "Cosmic Pocket Facebook Page and give the system user access to that Page and Instagram "
                f"account (pages seen: {[p.get('name') for p in pages]}), or set the INSTAGRAM_USER_ID secret.")
        _UID = linked[0]["id"]
    return _UID


def username():
    return _get(user_id(), fields="username").get("username", "")


def publish_reel(video_url, caption):
    uid = user_id()
    cid = _post(f"{uid}/media", media_type="REELS", video_url=video_url, caption=caption[:2200],
                share_to_feed="true")["id"]
    for _ in range(60):  # up to ~10 min
        time.sleep(10)
        s = _get(cid, fields="status_code,status")
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing error: {s}")
    else:
        raise RuntimeError("Instagram processing timed out")
    pid = _post(f"{uid}/media_publish", creation_id=cid)["id"]
    link = _get(pid, fields="permalink").get("permalink", "")
    log("Instagram reel published:", link)
    return link


def new_comments(seen):
    uid = user_id()
    me = username()
    media = _get(f"{uid}/media", fields="id,caption,comments_count", limit=15).get("data", [])
    out = []
    for m in media:
        if not m.get("comments_count"):
            continue
        cs = _get(f"{m['id']}/comments", fields="id,text,username,replies{username}", limit=50).get("data", [])
        for c in cs:
            if f"ig:{c['id']}" in seen or c.get("username") == me:
                continue
            if any(r.get("username") == me for r in c.get("replies", {}).get("data", [])):
                continue
            out.append({"id": f"ig:{c['id']}", "platform": "Instagram", "author": c.get("username", ""),
                        "text": c.get("text", "")[:500], "video_title": (m.get("caption") or "")[:80]})
    return out


def reply(comment_id, text):
    _post(f"{comment_id}/replies", message=text)


def refresh_token():
    """Only Instagram Login tokens expire (60 days). System-user tokens do not need refreshing."""
    if not _is_ig_login():
        return None, None
    r = _check(http("GET", "https://graph.instagram.com/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": _tok()}), "refresh")
    return r["access_token"], r.get("expires_in")
