"""Facebook Page Reels publishing (Graph API video_reels).

Needs FACEBOOK_PAGE_ID and a Page access token in FACEBOOK_PAGE_TOKEN with
pages_show_list, pages_read_engagement and pages_manage_posts. If FACEBOOK_PAGE_TOKEN
is missing, the Page token is fetched with INSTAGRAM_ACCESS_TOKEN (works when that
system-user token has the Page assigned and those permissions).
"""
import os
import time

from .common import env, http, log

VERSION = os.environ.get("META_GRAPH_VERSION", "v23.0")
GRAPH = f"https://graph.facebook.com/{VERSION}"
_TOKEN = None


def _check(r, what):
    if r.status_code >= 400:
        raise RuntimeError(f"Facebook {what} failed {r.status_code}: {r.text[:400]}")
    return r.json()


_PID = None


def _resolve():
    """Find (page_id, page_token). FACEBOOK_PAGE_TOKEN may be a Page token, or a never-expiring
    system-user token: a user token lists its Pages (with their Page tokens) under me/accounts.
    If it fails, the Instagram token is tried the same way."""
    want = os.environ.get("FACEBOOK_PAGE_ID", "").strip()
    for name in ("FACEBOOK_PAGE_TOKEN", "INSTAGRAM_ACCESS_TOKEN"):
        tok = os.environ.get(name, "").strip()
        if not tok:
            continue
        acc = http("GET", f"{GRAPH}/me/accounts", params={"fields": "id,name,access_token", "access_token": tok})
        pages = acc.json().get("data") if acc.status_code == 200 else None
        if pages:
            pick = next((p for p in pages if p.get("id") == want), pages[0])
            if pick.get("access_token"):
                return pick["id"], pick["access_token"]
        me = http("GET", f"{GRAPH}/me", params={"fields": "id", "access_token": tok})
        if me.status_code == 200 and acc.status_code != 200:
            return me.json()["id"], tok          # it is a Page token itself (me/accounts is for users)
        log(f"{name} gave no usable Facebook Page access")
    raise RuntimeError("No working Facebook Page access. Add a system-user token as FACEBOOK_PAGE_TOKEN (see SETUP.md).")


def page_id():
    global _PID, _TOKEN
    if not _PID:
        _PID, _TOKEN = _resolve()
    return _PID


def page_token():
    global _PID, _TOKEN
    if not _TOKEN:
        _PID, _TOKEN = _resolve()
    return _TOKEN


def page_name():
    r = _check(http("GET", f"{GRAPH}/{page_id()}", params={"fields": "name,followers_count",
                                                          "access_token": page_token()}), "page")
    return r.get("name", ""), r.get("followers_count")


def publish_reel(path, description):
    pid, tok = page_id(), page_token()
    start = _check(http("POST", f"{GRAPH}/{pid}/video_reels",
                        data={"upload_phase": "start", "access_token": tok}), "start")
    vid = start["video_id"]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        _check(http("POST", f"https://rupload.facebook.com/video-upload/{VERSION}/{vid}",
                    headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size),
                             "Content-Type": "application/octet-stream"},
                    data=f.read(), timeout=600), "upload")
    _check(http("POST", f"{GRAPH}/{pid}/video_reels",
                params={"video_id": vid, "upload_phase": "finish", "video_state": "PUBLISHED",
                        "description": description[:2200], "access_token": tok}), "publish")
    for _ in range(30):  # wait up to ~5 min for processing to finish
        time.sleep(10)
        st = _check(http("GET", f"{GRAPH}/{vid}", params={"fields": "status", "access_token": tok}),
                    "status").get("status", {})
        if st.get("video_status") in ("ready", "published") or st.get("publishing_phase", {}).get("status") == "complete":
            break
        for phase in ("uploading_phase", "processing_phase", "publishing_phase"):
            if st.get(phase, {}).get("status") == "error":
                raise RuntimeError(f"Facebook {phase} error: {st[phase].get('error', {}).get('message', st[phase])}")
    link = f"https://www.facebook.com/reel/{vid}"
    log("Facebook reel published:", link)
    return link


# ------------------------------------------------------------------ comments
def new_comments(seen):
    """New top-level comments on the Page's recent Reels that the Page hasn't answered yet.
    Reading needs pages_read_user_content (or pages_read_engagement) on the token."""
    pid, tok = page_id(), page_token()
    vids = _check(http("GET", f"{GRAPH}/{pid}/video_reels",
                       params={"fields": "id,description", "limit": 15, "access_token": tok}), "reels").get("data", [])
    out = []
    for v in vids:
        cs = _check(http("GET", f"{GRAPH}/{v['id']}/comments",
                         params={"fields": "id,message,from{id,name},comments.limit(25){from{id}}", "limit": 50,
                                 "filter": "toplevel", "access_token": tok}), "comments").get("data", [])
        for c in cs:
            who = c.get("from") or {}
            if f"fb:{c['id']}" in seen or who.get("id") == pid:
                continue
            if any((r.get("from") or {}).get("id") == pid for r in (c.get("comments") or {}).get("data", [])):
                continue
            out.append({"id": f"fb:{c['id']}", "platform": "Facebook", "author": who.get("name", "someone"),
                        "text": (c.get("message") or "")[:500], "video_title": (v.get("description") or "")[:80]})
    return out


def reply(comment_id, text):
    """Reply as the Page. Needs pages_manage_engagement on the token."""
    _check(http("POST", f"{GRAPH}/{comment_id}/comments", data={"message": text, "access_token": page_token()}), "reply")


def permissions():
    """Which permissions the Facebook token was granted (names only, never the token)."""
    tok = os.environ.get("FACEBOOK_PAGE_TOKEN", "").strip()
    r = http("GET", f"{GRAPH}/me/permissions", params={"access_token": tok})
    if r.status_code != 200:
        return None
    return sorted(p["permission"] for p in r.json().get("data", []) if p.get("status") == "granted")
