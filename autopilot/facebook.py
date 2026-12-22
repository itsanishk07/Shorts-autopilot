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


def page_id():
    """With a Page token, the token itself tells us the real Page id (the profile.php id can differ)."""
    global _PID
    if _PID:
        return _PID
    tok = os.environ.get("FACEBOOK_PAGE_TOKEN", "").strip()
    if tok:
        r = http("GET", f"{GRAPH}/me", params={"fields": "id,name", "access_token": tok})
        if r.status_code == 200 and r.json().get("id"):
            _PID = r.json()["id"]
            return _PID
    _PID = env("FACEBOOK_PAGE_ID").strip()
    return _PID


def page_token():
    global _TOKEN
    if _TOKEN:
        return _TOKEN
    tok = os.environ.get("FACEBOOK_PAGE_TOKEN", "").strip()
    if tok:
        # a Page token made from a short-lived user token expires; if it no longer works,
        # fall back to asking the never-expiring Instagram system-user token for the Page token
        chk = http("GET", f"{GRAPH}/me", params={"fields": "id", "access_token": tok})
        if chk.status_code != 200:
            log("FACEBOOK_PAGE_TOKEN no longer works; getting the Page token from the Instagram token instead")
            tok = ""
    if not tok:
        user_tok = env("INSTAGRAM_ACCESS_TOKEN").strip()
        r = _check(http("GET", f"{GRAPH}/{page_id()}", params={"fields": "access_token", "access_token": user_tok}),
                   "page token lookup")
        tok = r.get("access_token") or ""
        if not tok:
            raise RuntimeError("Could not get a Page token. Add the FACEBOOK_PAGE_TOKEN secret (see SETUP.md).")
    _TOKEN = tok
    return tok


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
