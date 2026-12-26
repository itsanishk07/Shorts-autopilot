"""Instagram Reels publishing + comment replies.

Works with both token types Meta hands out:
- Facebook Login for Business / system-user tokens (start with "EAA"): graph.facebook.com,
  Instagram account found through the linked Facebook Page or INSTAGRAM_USER_ID.
- Instagram Login tokens (start with "IG"): graph.instagram.com.
"""
import json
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
        _UID = _discover_fb_ig_id()
    return _UID


def _try(path, **params):
    try:
        return _get(path, **params)
    except Exception as e:  # noqa: BLE001
        log(f"lookup {path} failed: {str(e)[:200]}")
        return {}


def _discover_fb_ig_id():
    """Find the Instagram account a Facebook/system-user token can reach."""
    seen = []
    # 1. Instagram accounts linked to Pages the token can see
    for p in _try("me/accounts", fields="name,instagram_business_account{id,username}", limit=50).get("data", []):
        seen.append(f"page {p.get('name')}")
        if p.get("instagram_business_account"):
            return p["instagram_business_account"]["id"]
    # 2. Instagram accounts owned by or shared with the token's business portfolios
    for b in _try("me/businesses", fields="id,name", limit=25).get("data", []):
        seen.append(f"business {b.get('name')}")
        for edge in ("owned_instagram_accounts", "instagram_business_accounts", "client_instagram_assets"):
            for a in _try(f"{b['id']}/{edge}", fields="id,username", limit=25).get("data", []):
                return a["id"]
    # 3. Instagram accounts assigned directly to this (system) user
    for edge in ("assigned_instagram_accounts", "instagram_accounts"):
        for a in _try(f"me/{edge}", fields="id,username", limit=25).get("data", []):
            return a["id"]
    me = _try("me", fields="id,name")
    raise RuntimeError(f"Could not find the Instagram account for this token (token user: {me.get('name') or me.get('id')}; "
                       f"saw: {seen or 'nothing'}). Set the INSTAGRAM_USER_ID secret.")


def username():
    return _get(user_id(), fields="username").get("username", "")


def find_audio(query, avoid=()):
    """A licensed track from Instagram's music library (Audio API; Facebook-login tokens only).
    Picks at random among the top results, skipping ids in `avoid`, so posts don't share a song."""
    if _is_ig_login() or not query:
        return None
    try:
        r = http("GET", f"{base()}/ig_audio", params={"audio_type": "music", "user_id": user_id(),
                                                      "search_query": query, "access_token": _tok()})
        tracks = (r.json().get("audio") or []) if r.status_code == 200 else []
        avoid = {str(a) for a in avoid}
        silly = ("birthday", "lullaby", "nursery", "kids", "children", "christmas", "jingle", "xmas")
        ok = [t for t in tracks if (t.get("duration_in_ms") or 0) >= 15000
              and not any(w in (str(t.get("title", "")) + " " + str(t.get("display_artist", ""))).lower() for w in silly)]
        fresh = [t for t in ok if str(t.get("audio_id")) not in avoid][:6]
        import random
        return random.choice(fresh) if fresh else (ok[0] if ok else None)
    except Exception as e:  # noqa: BLE001
        log("Instagram music search failed:", e)
        return None


def _container(uid, video_url, caption, audio):
    data = dict(media_type="REELS", video_url=video_url, caption=caption[:2200], share_to_feed="true")
    if audio:
        data["audio_configuration"] = json.dumps({"audio_id": audio["audio_id"], "audio_volume": 100, "video_volume": 0})
    return _post(f"{uid}/media", **data)["id"]


def _wait(cid):
    for _ in range(60):  # up to ~10 min
        time.sleep(10)
        s = _get(cid, fields="status_code,status")
        if s.get("status_code") == "FINISHED":
            return
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing error: {s}")
    raise RuntimeError("Instagram processing timed out")


def publish_reel(video_url, caption, audio_query=None, audio_id=None, fallback_url=None, require_audio=False):
    """audio_id attaches one exact Instagram sound (the video's own audio is muted). If Instagram
    refuses it, fallback_url (a copy with our own music) is posted instead, never a silent reel."""
    uid = user_id()
    audio = {"audio_id": audio_id} if audio_id else find_audio(audio_query)
    cid = None
    if audio:
        try:
            cid = _container(uid, video_url, caption, audio)
            _wait(cid)
            log(f"Instagram music: {audio.get('title') or audio['audio_id']} {audio.get('display_artist') or ''}")
        except Exception as e:  # noqa: BLE001  post with our own soundtrack instead
            if require_audio:
                raise RuntimeError(f"Instagram would not attach the chosen sound: {str(e)[:300]}")
            log("Instagram would not attach the track, using our own music:", str(e)[:300])
            cid = None
            if fallback_url:
                video_url = fallback_url
    if not cid:
        cid = _container(uid, video_url, caption, None)
        _wait(cid)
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
