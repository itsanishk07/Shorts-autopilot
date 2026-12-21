"""YouTube uploads and comment replies through the official YouTube Data API v3."""
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from .common import env, log

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]


def client():
    creds = Credentials(None, refresh_token=env("YOUTUBE_REFRESH_TOKEN"),
                        client_id=env("YOUTUBE_CLIENT_ID"), client_secret=env("YOUTUBE_CLIENT_SECRET"),
                        token_uri="https://oauth2.googleapis.com/token", scopes=SCOPES)
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(path, meta, cfg):
    yt = client()
    p = cfg["posting"]
    tags = [h for h in meta.get("hashtags", []) if h.lower() != "shorts"]
    desc = (meta.get("description", "") + "\n\n" +
            " ".join(f"#{h}" for h in ["Shorts"] + tags) +
            ("\n\nFootage: " + ", ".join(sorted(set(meta.get("credits", [])))) if meta.get("credits") else ""))
    body = {
        "snippet": {"title": meta["title"][:100], "description": desc[:4900], "tags": tags[:15],
                    "categoryId": str(p.get("youtube_category_id", "27")),
                    "defaultLanguage": cfg["channel"].get("language", "en"),
                    "defaultAudioLanguage": cfg["channel"].get("language", "en")},
        "status": {"privacyStatus": p.get("youtube_privacy", "public"),
                   "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": bool(cfg["content"].get("mark_as_ai_altered", False))},
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(path, mimetype="video/mp4", resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    log("YouTube upload done:", vid, resp["status"].get("privacyStatus"))
    return f"https://youtube.com/shorts/{vid}", resp["status"].get("privacyStatus")


def verify_public(url):
    """After an upload, re-read the video. Returns (privacy, note). Waits briefly for processing."""
    import time
    yt = client()
    vid = url.rsplit("/", 1)[-1]
    st = {}
    for _ in range(6):
        items = yt.videos().list(part="status", id=vid).execute().get("items", [])
        st = items[0]["status"] if items else {}
        if st.get("uploadStatus") in ("processed", "rejected", "failed"):
            break
        time.sleep(10)
    note = st.get("rejectionReason") or st.get("failureReason") or ""
    return st.get("privacyStatus", "unknown"), note


def delete(url):
    client().videos().delete(id=url.rsplit("/", 1)[-1]).execute()


def my_channel_id(yt):
    return yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]


def new_comments(seen):
    yt = client()
    me = my_channel_id(yt)
    out = []
    res = yt.commentThreads().list(part="snippet", allThreadsRelatedToChannelId=me, order="time",
                                   maxResults=50, textFormat="plainText").execute()
    titles = {}
    for t in res.get("items", []):
        top = t["snippet"]["topLevelComment"]
        cid = top["id"]
        sn = top["snippet"]
        if f"yt:{cid}" in seen or sn.get("authorChannelId", {}).get("value") == me:
            continue
        if t["snippet"].get("totalReplyCount", 0) > 0:
            continue  # already has a reply (maybe yours)
        vid = t["snippet"].get("videoId")
        if vid and vid not in titles:
            items = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
            titles[vid] = items[0]["snippet"]["title"] if items else ""
        out.append({"id": f"yt:{cid}", "platform": "YouTube", "author": sn.get("authorDisplayName", ""),
                    "text": sn.get("textDisplay", "")[:500], "video_title": titles.get(vid, "")})
    return out


def reply(comment_id, text):
    yt = client()
    yt.comments().insert(part="snippet",
                         body={"snippet": {"parentId": comment_id, "textOriginal": text}}).execute()
