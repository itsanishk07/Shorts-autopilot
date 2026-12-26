"""Entry point: python -m autopilot.cli <generate|post|comments|command|refresh-ig|trends>"""
import datetime as dt
import math
import json
import os
import re
import sys

from . import agents, footage, gh, trends, tts, video, writer
from .common import OUT, ROOT, env, http, load_config, load_state, log, save_state

HELP_VIDEO = """**Reply to this issue with one command:**
- `/approve` : queue it for the next posting slot
- `/now` : approve and post immediately
- `/reject` : throw it away
- `/title Your better title` : change the title (then `/approve`)"""

HELP_REPLIES = """**Reply to this issue with one command:**
- `/approve all` : post every reply below
- `/approve 1 3 4` : post only those numbers
- `/edit 2 Your own reply text` : change a reply (it stays pending, then approve)
- `/skip` : post nothing and close"""


def today():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def build_caption(meta, cfg):
    tags = " ".join(f"#{h}" for h in meta.get("hashtags", []))
    cta = cfg["channel"].get("call_to_action", "")
    credits = [c.split("/", 1)[1].strip() for c in meta.get("credits", []) if c.startswith("Wikimedia")]
    credit_line = ("Images: NASA; Wikimedia Commons: " + "; ".join(credits)) if credits else ""
    parts = [meta["title"], meta.get("description", ""), cta, credit_line, tags]
    return "\n\n".join(p for p in parts if p).strip()


def video_issue_body(meta):
    srcs = "\n".join(f"- {s}" for s in meta.get("sources", [])) or "- (none given)"
    body = f"""### {meta['title']}

**Watch the video:** {meta['video_url']}

**Why today:** {meta.get('trend_reason', '')}

{agents.review_markdown(meta.get('review'))}

**Music:** original score, {meta.get('music', {}).get('mood', 'wonder')} mood at {meta.get('music', {}).get('bpm', 80)} BPM.{(' Optional on Instagram: add the trending sound "' + meta['ig_sound'] + '" in the app before sharing.') if meta.get('ig_sound') else ''}

**Voiceover script**
> {meta['script']}

**Caption**
```
{meta['caption']}
```

**Fact sources (please spot-check)**
{srcs}

---
{HELP_VIDEO}
"""
    return gh.write_meta(body, meta)


# ------------------------------------------------------------------ generate
def _footage_order(cfg, idea):
    order = list(cfg.get("footage", {}).get("sources", ["nasa", "commons", "ai"]))
    if str(idea.get("visual_source", "")).lower() != "nasa" and "nasa" in order:
        order.remove("nasa")
        order.append("nasa")
    return order


def make_video(idea, cfg, work, name):
    """Voice, footage per beat, render. Returns (file, seconds, clips used)."""
    audio, words = tts.synthesize(idea["script"], cfg, str(work / "voice"))
    total = tts.duration(audio) + 0.5
    beats = idea.get("beats") or [{"text": idea["script"], "visual": q} for q in idea["footage_queries"][:1]]
    times = video.beat_times(beats, words, total)
    per_beat = footage.find_for_beats(beats, video.shots_for(times), str(work),
                                      cfg["channel"]["niche"][:60], _footage_order(cfg, idea), cfg=cfg)
    # a beat only "has a picture" if it found its own; borrowed pictures don't count
    empty = sum(1 for pool in per_beat if not any(not c.get("filled") for c in pool)) / max(1, len(per_beat))
    if empty > float(cfg.get("footage", {}).get("max_empty_beats", 0.4)):
        # mostly title cards looks cheap: drop this idea instead of publishing it
        raise RuntimeError(f"only {1 - empty:.0%} of beats found a fitting visual; skipping this idea")
    slug = re.sub(r"[^a-z0-9]+", "-", idea["title"].lower()).strip("-")[:40]
    out_file = str(work / f"{name}-{slug}.mp4")
    secs = video.render(audio, words, per_beat, cfg, str(work), out_file, beats=beats,
                        music_style=idea.get("music"))
    return out_file, secs, [c for pool in per_beat for c in pool]


def quick_left(cfg, state):
    """True while config quick_queue still holds an owner-picked quick post that hasn't been made."""
    done = set(state.get("used_quick_ids", []))
    return any(q.get("nasa_id") not in done for q in cfg.get("quick_queue") or [])


def only_owner(cfg):
    """tonight_topics.only: the owner wants to see topics before anything is made, so tonight's run
    makes only the topics and scripts listed in config (no auto-picked videos; a quick post only from quick_queue)."""
    t = cfg.get("tonight_topics") or {}
    return bool(t.get("only")) and not os.environ.get("GENERATE_TOPIC")   # stays on until the owner turns it off


def run_team(cfg, state, n, topic=None, owner=None, use_issue=True):
    """The Chief of Staff's daily run: Trend scout -> Writer -> Music scout -> Critic (one rewrite)
    -> best n scripts. Returns (ideas ready to produce, plan dict for the daily report)."""
    issue = agents.director_issue() if use_issue else None
    guidance = agents.owner_guidance(issue, owner) if issue else []
    bank = list(cfg.get("owner_ideas") or [])
    if bank and not topic:
        guidance = guidance + ["Owner's idea bank: make at least one of today's videos from this list, "
                               "best first, skipping any already in the used-topics list: " + " | ".join(bank)]
    tonight = cfg.get("tonight_topics") or {}
    if not topic and str(tonight.get("utc_date")) == today() and tonight.get("topics"):
        guidance = guidance + ["The owner picked tonight's topics. Make one video for EACH of these, in this "
                               "order, before any other idea, and never drop them for scoring lower: "
                               + " | ".join(tonight["topics"])
                               + (". Notes: " + tonight["notes"] if tonight.get("notes") else "")]
        log("Tonight's owner topics:", " | ".join(tonight["topics"]))
    items = trends.collect(cfg)
    used = state.get("used_topics", [])
    try:
        brief = agents.trend_scout(cfg, items, used, guidance)
    except Exception as e:  # noqa: BLE001  the writer can still work from raw trends
        log("Trend scout failed:", e)
        brief = {"summary": "", "opportunities": []}
    k = max(n, int(cfg.get("team", {}).get("ideas_to_write", n + 1)))
    if only_owner(cfg) and (not tonight.get("topics") or str(tonight.get("utc_date")) != today()):
        ideas = []   # the owner approves topics first: tonight makes only the scripts in config
    else:
        ideas = writer.pick_and_write(cfg, items, used, topic=topic, n=k, brief=brief, guidance=guidance)
    owner_n = 1 if topic else (len(tonight["topics"]) if (str(tonight.get("utc_date")) == today()
                                                           and tonight.get("topics")) else 0)
    for i, idea in enumerate(ideas):
        idea["owner_pick"] = i < owner_n   # the writer is told to write the owner's topics first, in order
    # scripts written out in full in config (tonight_topics.scripts) are made word for word, first
    if not topic and str(tonight.get("utc_date")) == today():
        scripted = [writer.clean_idea(cfg, json.loads(json.dumps(x))) for x in (tonight.get("scripts") or [])]
        scripted = [x for x in scripted if x and x["title"] not in state.get("used_topics", [])]   # made once only
        for x in scripted:
            x["owner_pick"], x["owner_script"] = True, True
        if scripted:
            log("Owner's own scripts:", " | ".join(x["title"] for x in scripted))
            ideas = scripted + ideas
    try:
        music = agents.music_scout(cfg, items, [i["title"] for i in ideas])
    except Exception as e:  # noqa: BLE001
        log("Music scout failed:", e)
        music = {"default": {"mood": "wonder", "bpm": 80, "pulse": False}}
    threshold = float(cfg.get("team", {}).get("critic_pass_score", 7.5))
    try:
        reviews = agents.critic(cfg, ideas, brief, guidance)
    except Exception as e:  # noqa: BLE001
        log("Critic failed:", e)
        reviews = [{"verdict": "pass", "overall": None, "note": "critic unavailable"} for _ in ideas]
    final, dropped = [], []
    for idea, rev in zip(ideas, reviews):
        log(f"Critic: {rev.get('overall')}/10 {rev.get('verdict')} - {idea.get('title')} - {rev.get('note', '')[:160]}")
        if idea.get("owner_script"):   # the owner's exact script: the critic's notes are shown, nothing is rewritten
            rev["note"] = (rev.get("note") or "") + " (your script, made word for word)"
            idea["review"], idea["music"] = rev, agents.music_for(music, idea["title"])
            idea["ig_sound"] = music.get("instagram_sound_tip") or ""
            final.append(idea)
            continue
        if rev.get("verdict") == "revise":
            fixed = agents.revise(cfg, idea, rev.get("fixes", []))
            if fixed:
                fixed = writer.clean_idea(cfg, fixed)
            if fixed:
                try:
                    rev2 = agents.critic(cfg, [fixed], brief, guidance)[0]
                except Exception:  # noqa: BLE001
                    rev2 = {"verdict": "pass", "overall": rev.get("overall"), "note": "re-review unavailable"}
                log(f"Critic after rewrite: {rev2.get('overall')}/10 {rev2.get('verdict')} - {fixed.get('title')}")
                if rev2.get("verdict") == "pass" or float(rev2.get("overall") or 0) >= threshold:
                    rev2["note"] = (rev2.get("note") or "") + " (rewritten once after the first review)"
                    idea, rev = fixed, rev2
                else:
                    better = (fixed, rev2) if float(rev2.get("overall") or 0) >= float(rev.get("overall") or 0) else (idea, rev)
                    dropped.append(better)
                    continue
            else:
                dropped.append((idea, rev))
                continue
        elif rev.get("verdict") == "drop":
            dropped.append((idea, rev))
            continue
        idea["review"] = rev
        idea["music"] = agents.music_for(music, idea["title"])
        idea["ig_sound"] = music.get("instagram_sound_tip") or ""
        final.append(idea)
    # the owner's own topics are always made, whatever the critic scored them
    for idea, rev in [d for d in dropped if d[0].get("owner_pick")]:
        rev["note"] = (rev.get("note") or "") + " (your topic, so it is made whatever the score)"
        idea["review"], idea["music"] = rev, agents.music_for(music, idea["title"])
        idea["ig_sound"] = music.get("instagram_sound_tip") or ""
        final.append(idea)
        dropped.remove((idea, rev))
    floor = float(cfg.get("team", {}).get("critic_floor", 7.0))
    if len(final) < n:
        # not enough passed: promote the best near-misses rather than make nothing today
        spare = sorted([d for d in dropped if float(d[1].get("overall") or 0) >= floor],
                       key=lambda d: -float(d[1].get("overall") or 0))
        for idea, rev in spare[: n - len(final) + 2]:   # +2 backups in case a topic has no pictures
            rev["note"] = (rev.get("note") or "") + " (below the critic's bar, made as the best available)"
            idea["review"], idea["music"] = rev, agents.music_for(music, idea["title"])
            idea["ig_sound"] = music.get("instagram_sound_tip") or ""
            final.append(idea)
            dropped.remove((idea, rev))
    last = float(cfg.get("team", {}).get("critic_last_resort", 6.0))
    # still short: fill today's slots with the best remaining scripts at or above the last-resort score
    for idea, rev in sorted([d for d in dropped if float(d[1].get("overall") or 0) >= last],
                            key=lambda d: -float(d[1].get("overall") or 0))[: max(0, n - len(final))]:
        rev["note"] = (rev.get("note") or "") + " (below the critic's bar; one of the best of the batch)"
        idea["review"], idea["music"] = rev, agents.music_for(music, idea["title"])
        idea["ig_sound"] = music.get("instagram_sound_tip") or ""
        final.append(idea)
        dropped.remove((idea, rev))
    final.sort(key=lambda i: (not i.get("owner_pick"), -float((i.get("review") or {}).get("overall") or 0)))
    plan = {"items": items, "brief": brief, "music": music, "picked": final[:n], "dropped": dropped, "guidance": guidance,
            "issue": issue}
    log(f"Team: {len(ideas)} written, {len(final)} passed the critic, producing {len(final[:n])}")
    return final, plan   # ranked; callers produce until n videos succeed (a topic with no usable pictures is skipped)


def plan_markdown(plan, made):
    b, m = plan["brief"], plan["music"]
    lines = [f"## Daily plan, {today()}", "", f"**Trend scout:** {b.get('summary', '')}", ""]
    for o in b.get("opportunities", [])[:6]:
        lines.append(f"- {o.get('rank', '')}. {o.get('angle') or o.get('topic')} (heat {o.get('heat', '?')}/10): "
                     f"{o.get('why_now', '')}")
    d = m.get("default", {})
    lines += ["", f"**Music scout:** {m.get('summary', '')} Score: {d.get('mood')} at {d.get('bpm')} BPM."
              + (f" Optional Instagram sound: {m['instagram_sound_tip']} ({m.get('instagram_sound_why', '')})"
                 if m.get("instagram_sound_tip") else ""), "", "**Critic and producer:**"]
    for title, url, rev in made:
        lines.append(f"- Made: [{title}]({url}), score {rev.get('overall')}/10. {rev.get('note', '')}")
    for idea, rev in plan["dropped"]:
        lines.append(f"- Dropped: {idea.get('title')} ({rev.get('overall')}/10): {rev.get('note', '')}")
    if plan["guidance"]:
        lines += ["", f"_Followed your latest guidance: {plan['guidance'][-1][:200]}_"]
    lines += ["", "Each video waits for your `/approve` on its review issue. Reply here to steer the team."]
    return "\n".join(lines)


def cmd_chat():
    """Chief of Staff answers the owner's comment on the Chief of Staff issue."""
    agents.director_reply(load_config(), int(env("ISSUE_NUMBER")))


def cmd_preview():
    """Render sample videos without opening review issues (nothing can be posted from them).
    PREVIEW_TOPIC forces the first video's topic; PREVIEW_COUNT sets how many to make."""
    cfg, state = load_config(), load_state()
    n = int(os.environ.get("PREVIEW_COUNT") or 2)
    ideas, plan = run_team(cfg, state, n, topic=os.environ.get("PREVIEW_TOPIC") or None, use_issue=False)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    links = []
    for k, idea in enumerate(ideas, 1):
        if len(links) >= n:
            break
        try:
            work = OUT / f"preview-{stamp}-{k}"
            work.mkdir(parents=True, exist_ok=True)
            out_file, secs, _ = make_video(idea, cfg, work, f"preview-{k}")
            body = (f"Sample only, not queued for posting.\n\n{agents.review_markdown(idea.get('review'))}\n\n"
                    f"Music: {idea.get('music')}\n\n**Script**\n> {idea['script']}\n\n"
                    f"Format: {idea.get('format', '')} / hook: {idea.get('hook_style', '')}\n\n"
                    "Sources:\n" + "\n".join(f"- {s}" for s in idea.get("sources", [])))
            _, url = gh.create_release_with_asset(f"preview-{stamp}-{k}", f"Preview: {idea['title']}", body, out_file)
            links.append(url)
            log(f"PREVIEW {k}: {idea['title']} ({secs:.1f}s) {url}")
        except Exception as e:  # noqa: BLE001
            log(f"Preview {k} failed: {e}")
    if not links:
        sys.exit("No preview was produced.")


def cmd_score():
    """Score the owner's own ideas: the Writer drafts one script per idea and the Critic marks each
    out of 10. IDEAS holds the ideas, one per line or separated by |. Nothing is rendered or posted."""
    cfg = load_config()
    raw = os.environ.get("IDEAS", "")
    ideas_in = [x.strip(" -•\t") for x in raw.replace("|", "\n").splitlines() if x.strip(" -•\t")]
    if not ideas_in:
        sys.exit("No ideas given (IDEAS is empty).")
    scripts = []
    for topic in ideas_in:
        try:
            got = writer.pick_and_write(cfg, [], [], topic=topic, n=1)
            scripts.append(got[0] if got else None)
        except Exception as e:  # noqa: BLE001
            log(f"Writer failed on {topic!r}: {e}")
            scripts.append(None)
    ok = [s for s in scripts if s]
    reviews = agents.critic(cfg, ok, {"summary": ""}, []) if ok else []
    it = iter(reviews)
    lines = ["| Your idea | Script title | Score | Why |", "|---|---|---|---|"]
    for topic, s in zip(ideas_in, scripts):
        r = next(it) if s else {}
        why = (r.get("note") or "writer could not draft it").replace("|", "/").replace("\n", " ")
        lines.append(f"| {topic} | {(s or {}).get('title', '-')} | {r.get('overall', '-')}/10 | {why} |")
        log(f"SCORE {r.get('overall', '-')}/10 | {topic} | {(s or {}).get('title', '-')} | {why}")
    table = "\n".join(lines)
    print(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Critic scores for your ideas\n\n" + table + "\n")


def vary_music(style, state):
    """Keep each narrated video's score different from the last two: another mood, tempo and feel."""
    import random
    from . import sound
    m = dict(style or {})
    recent = state.get("recent_moods", [])[-2:]
    if not m.get("mood") or m["mood"] in recent:
        m["mood"] = random.choice([x for x in sound.MOODS if x not in recent] or list(sound.MOODS))
    last = state.get("recent_music", [{}])[-1] if state.get("recent_music") else {}
    if last and bool(last.get("pulse")) == bool(m.get("pulse")):
        m["pulse"] = not m.get("pulse")
    if last and abs(float(last.get("bpm") or 80) - float(m.get("bpm") or 80)) < 12:
        m["bpm"] = random.choice([62, 72, 92, 110, 124])
    state.setdefault("recent_moods", []).append(m["mood"])
    state["recent_music"] = (state.get("recent_music", []) + [{"pulse": bool(m.get("pulse")), "bpm": m.get("bpm")}])[-5:]
    log(f"Score: {m.get('mood')} mood, {m.get('bpm')} BPM, pulse={bool(m.get('pulse'))}")
    return m


def cmd_generate():
    cfg, state = load_config(), load_state()
    gh.ensure_labels()
    n = int(cfg["content"].get("videos_per_day", 3))
    n = int(os.environ.get("GENERATE_COUNT") or n)
    if only_owner(cfg):
        t = cfg["tonight_topics"]
        n = len(t.get("topics") or []) + len(t.get("scripts") or []) if str(t.get("utc_date")) == today() else 0
        log(f"Owner-approved topics only tonight: {n}")
    ideas, plan = run_team(cfg, state, n, topic=os.environ.get("GENERATE_TOPIC") or None,
                           owner=os.environ.get("REPO_OWNER"))
    items = plan["items"]
    day = today()
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / f"{day}.md").write_text(trends.report_markdown(items, ideas), encoding="utf-8")
    labels = ["video", "pending-review"] if cfg["posting"].get("require_approval", True) else ["video", "approved"]
    made, made_list = 0, []
    for k, idea in enumerate(ideas, 1):
        if made >= n:
            break
        try:
            work = OUT / f"{day}-{k}"
            work.mkdir(parents=True, exist_ok=True)
            idea["music"] = vary_music(idea.get("music"), state)
            out_file, secs, clips = make_video(idea, cfg, work, f"{day}-{k}")
            tag = f"v-{day}-{k}-{dt.datetime.now().strftime('%H%M%S')}"
            meta = {**idea, "tag": tag, "seconds": round(secs, 1),
                    "credits": sorted({c["credit"] for c in clips if c.get("credit")})}
            meta["caption"] = build_caption(meta, cfg)
            _, url = gh.create_release_with_asset(tag, idea["title"], "Draft video awaiting review.", out_file)
            meta["video_url"] = url
            issue = gh.create_issue(f"Review: {idea['title']}", video_issue_body(meta), labels)
            log(f"Created review issue #{issue['number']}")
            made_list.append((idea["title"], issue.get("html_url", ""), idea.get("review") or {}))
            state.setdefault("used_topics", []).append(idea["title"])
            made += 1
        except Exception as e:  # noqa: BLE001  keep going with the other ideas
            log(f"Idea {k} failed: {e}")
    # a manual run with a topic or a count is an extra batch: the nightly run already made the quick post
    if (int(cfg["content"].get("quick_posts_per_day", 0) or 0) > 0 and not os.environ.get("GENERATE_TOPIC")
            and not os.environ.get("GENERATE_COUNT") and (not only_owner(cfg) or quick_left(cfg, state))):
        try:
            from . import quick
            quick.daily(cfg, state, labels)
        except Exception as e:  # noqa: BLE001  the narrated videos still count
            log(f"Quick post failed: {e}")
    save_state(state)
    if plan.get("issue"):
        try:
            gh.comment(plan["issue"]["number"], plan_markdown(plan, made_list))
        except Exception as e:  # noqa: BLE001
            log("Could not post the daily plan:", e)
    if made == 0:
        sys.exit("No videos were produced today. Check the log above.")


# ------------------------------------------------------------------ post
def post_issue(issue, cfg):
    meta = gh.read_meta(issue)
    n = issue["number"]
    path = OUT / f"post-{n}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    r = http("GET", meta["video_url"], timeout=300)
    r.raise_for_status()
    path.write_bytes(r.content)
    errors, done = [], []
    yt_mode = str(cfg["posting"].get("youtube", "manual")).lower()
    tags = " ".join(f"#{h}" for h in meta.get("hashtags", []))
    kit = (f"In the YouTube app tap + > Short, pick the video from {meta['video_url']} and paste:\n\n"
           f"Title: `{meta['title']}`\n\nDescription:\n```\n{meta.get('description', '')}\n\n{tags}\n```")
    if yt_mode == "manual" and not meta.get("yt_url"):
        meta["yt_url"] = "manual"
        done.append("YouTube is in manual mode. " + kit)
    elif yt_mode in ("true", "api") and not meta.get("yt_url"):
        try:
            from . import youtube
            url, _ = youtube.upload(str(path), meta, cfg)
            privacy, note = youtube.verify_public(url)
            wanted = cfg["posting"].get("youtube_privacy", "public")
            if privacy == wanted:
                meta["yt_url"] = url
                done.append(f"YouTube ({privacy}): {url}")
            else:
                # YouTube locked the API upload (e.g. private until audit). Remove that copy and
                # fall back to a manual upload so the Short still goes out publicly.
                try:
                    youtube.delete(url)
                    removed = "The locked copy was deleted."
                except Exception as de:  # noqa: BLE001
                    removed = f"Could not delete the locked copy ({str(de)[:120]}); delete {url} in YouTube Studio."
                meta["yt_url"] = "manual"
                done.append(f"YouTube kept the API upload as **{privacy}** {('(' + note + ') ') if note else ''}"
                            f"instead of {wanted}. {removed} Upload it by hand instead: " + kit)
        except Exception as e:  # noqa: BLE001
            errors.append(f"YouTube: {e}")
    if cfg["posting"].get("facebook") and os.environ.get("FACEBOOK_PAGE_ID") and not meta.get("fb_url"):
        try:
            from . import facebook
            meta["fb_url"] = facebook.publish_reel(str(path), meta["caption"])
            done.append(f"Facebook: {meta['fb_url']}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"Facebook: {e}")
    if cfg["posting"].get("instagram") and not meta.get("ig_url"):
        try:
            from . import instagram
            meta["ig_url"] = instagram.publish_reel(meta["video_url"], meta["caption"],
                                                    audio_query=meta.get("ig_audio_query"),
                                                    audio_id=meta.get("ig_audio_id") or None) or "posted"
            done.append(f"Instagram: {meta['ig_url']}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"Instagram: {e}")
    gh.update_issue(n, body=gh.write_meta(issue["body"], meta))
    if done:
        gh.comment(n, "Posted:\n" + "\n".join(f"- {d}" for d in done))
    if errors:
        gh.comment(n, "Some posting failed:\n" + "\n".join(f"- {e[:600]}" for e in errors) +
                   "\n\nFix the cause, then comment `/approve` to retry only the failed platform.")
        gh.add_labels(n, ["failed"])
        gh.remove_label(n, "approved")
        gh.remove_label(n, "pending-review")
    else:
        gh.add_labels(n, ["posted"])
        gh.remove_label(n, "approved")
        gh.update_issue(n, state="closed")
    return not errors


def cmd_recap_post():
    """One special Instagram-only post on a set date (config recap_post), with an exact Instagram sound.
    The owner posts the same video on YouTube and Facebook by hand, adding the song in each app."""
    cfg = load_config()
    rp = cfg.get("recap_post") or {}
    if not rp or (str(rp.get("date")) != today() and not os.environ.get("FORCE")):
        log("No special post today.")
        return
    from . import instagram
    try:   # the trending song is the point of this post: without it, nothing posts and Anish posts by hand
        link = instagram.publish_reel(rp["video_url"], rp["caption"], audio_id=str(rp["audio_id"]), require_audio=True)
    except Exception as e:  # noqa: BLE001
        gh.create_issue(f"Post by hand: {rp.get('title', 'special post')}",
                        f"Instagram would not take the post with the chosen song, so nothing was posted.\n\n"
                        f"Please post the silent copy yourself on Instagram, YouTube and Facebook and add the song "
                        f"in each app: {rp['video_url']}\n\nCaption:\n\n{rp['caption']}\n\nError: {str(e)[:300]}",
                        ["needs-you"])
        raise
    gh.create_issue(f"Posted: {rp.get('title', 'special post')}",
                    f"Live on Instagram: {link}\n\nNow post the silent copy on YouTube and Facebook and add the song in each app.",
                    ["posted"])


def cmd_post(issue_number=None):
    cfg = load_config()
    if cfg["posting"].get("instagram") and not os.environ.get("INSTAGRAM_ACCESS_TOKEN"):
        log("INSTAGRAM_ACCESS_TOKEN is not set yet (SETUP.md step 5), so nothing is posted.")
        return
    if issue_number:
        issue = gh.get_issue(int(issue_number))
    else:
        kind = os.environ.get("POST_KIND", "main")   # the 9:30 PM slot posts quick posts only
        now = dt.datetime.now(dt.timezone.utc)
        if kind == "main" and now.hour >= 12 and today() in [str(d) for d in cfg["posting"].get("hold_evening_slot", [])]:
            log("Evening slot held for a special post today; the queue waits for the next slot.")
            return
        queue = [i for i in gh.open_issues(["video", "approved"]) if "pull_request" not in i
                 and (any(l["name"] == "quick" for l in i.get("labels", [])) == (kind == "quick"))]
        hours = float(cfg["posting"].get("auto_post_after_hours", 0) or 0)
        if not queue and hours > 0:
            cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
            queue = [i for i in gh.open_issues(["video", "pending-review"]) if "pull_request" not in i
                     and dt.datetime.fromisoformat(i["created_at"].replace("Z", "+00:00")) < cutoff]
            if queue:
                gh.comment(queue[0]["number"], f"No review after {hours:g} hours, so posting it automatically.")
        if not queue:
            log("Nothing approved to post in this slot.")
            return
        issue = queue[0]
    log(f"Posting issue #{issue['number']}: {issue['title']}")
    if not post_issue(issue, cfg):
        sys.exit(1)


# ------------------------------------------------------------------ comments
def cmd_comments():
    cfg, state = load_config(), load_state()
    if not cfg.get("comments", {}).get("enabled", True):
        return
    gh.ensure_labels()
    seen = set(state.get("seen_comments", []))
    found = []
    if str(cfg["posting"].get("youtube")).lower() != "off" and os.environ.get("YOUTUBE_REFRESH_TOKEN"):
        try:
            from . import youtube
            found += youtube.new_comments(seen)
        except Exception as e:  # noqa: BLE001
            log("YouTube comments failed:", e)
    if cfg["posting"].get("instagram") and os.environ.get("INSTAGRAM_ACCESS_TOKEN"):
        try:
            from . import instagram
            found += instagram.new_comments(seen)
        except Exception as e:  # noqa: BLE001
            log("Instagram comments failed:", e)
    if cfg["posting"].get("facebook") and os.environ.get("FACEBOOK_PAGE_ID"):
        try:
            from . import facebook
            found += facebook.new_comments(seen)
        except Exception as e:  # noqa: BLE001
            log("Facebook comments failed:", e)
    found = found[: cfg["comments"].get("max_replies_per_run", 20)]
    log(f"{len(found)} new comments")
    if not found:
        return
    drafts = writer.draft_replies(cfg, "YouTube/Instagram/Facebook", found)
    by_id = {c["id"]: c for c in found}
    items, lines = [], []
    for n, d in enumerate([d for d in drafts if d["id"] in by_id], 1):
        c = by_id[d["id"]]
        items.append({"n": n, "id": d["id"], "reply": d["reply"]})
        lines.append(f"**{n}.** [{c['platform']}] **@{c['author']}** on _{c['video_title'][:60]}_\n"
                     f"> {c['text']}\n\nReply: {d['reply']}\n")
    state["seen_comments"] = list(seen | set(by_id))
    save_state(state)
    if not items:
        log("All new comments were spam or not worth replying to.")
        return
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body = gh.write_meta(HELP_REPLIES + "\n\n---\n\n" + "\n".join(lines), {"items": items})
    issue = gh.create_issue(f"Comment replies to approve ({len(items)}), {stamp}", body, ["replies"])
    log(f"Created replies issue #{issue['number']}")


def post_replies(issue, numbers):
    meta = gh.read_meta(issue)
    ok, bad = [], []
    for it in meta.get("items", []):
        if numbers != "all" and it["n"] not in numbers:
            continue
        platform, cid = it["id"].split(":", 1)
        try:
            if platform == "yt":
                from . import youtube
                youtube.reply(cid, it["reply"])
            elif platform == "fb":
                from . import facebook
                facebook.reply(cid, it["reply"])
            else:
                from . import instagram
                instagram.reply(cid, it["reply"])
            ok.append(it["n"])
        except Exception as e:  # noqa: BLE001
            bad.append(f"{it['n']}: {str(e)[:300]}")
    msg = f"Posted replies: {', '.join(map(str, ok)) or 'none'}"
    if bad:
        msg += "\n\nFailed:\n" + "\n".join(f"- {b}" for b in bad)
    gh.comment(issue["number"], msg)
    gh.update_issue(issue["number"], state="closed")


# ------------------------------------------------------------------ issue commands
def cmd_command():
    author = env("COMMENT_AUTHOR")
    if author.lower() != env("REPO_OWNER").lower():
        log(f"Ignoring command from {author}: only the repo owner can approve.")
        return
    n = int(env("ISSUE_NUMBER"))
    text = env("COMMENT_BODY").strip()
    issue = gh.get_issue(n)
    if issue.get("state") == "closed":
        log("Issue is closed; ignoring command.")
        return
    labels = {l["name"] for l in issue.get("labels", [])}
    first = text.split()[0].lower() if text else ""
    cfg = load_config()

    if "video" in labels:
        if first == "/approve":
            gh.remove_label(n, "pending-review")
            gh.remove_label(n, "failed")
            gh.add_labels(n, ["approved"])
            gh.comment(n, "Approved. It will go out at the next posting slot.")
        elif first == "/now":
            gh.remove_label(n, "pending-review")
            gh.remove_label(n, "failed")
            gh.add_labels(n, ["approved"])
            post_issue(gh.get_issue(n), cfg)
        elif first == "/reject":
            meta = gh.read_meta(issue)
            if meta.get("tag"):
                gh.delete_release(meta["tag"])
            gh.comment(n, "Rejected and deleted.")
            gh.update_issue(n, state="closed", state_reason="not_planned")
        elif first == "/title":
            new = text[len("/title"):].strip()[:100]
            meta = gh.read_meta(issue)
            meta["title"] = new
            meta["caption"] = build_caption(meta, cfg)
            gh.update_issue(n, title=f"Review: {new}", body=video_issue_body(meta))
            gh.comment(n, f"Title changed to **{new}**. Comment `/approve` when ready.")
    elif "replies" in labels:
        if first == "/approve":
            rest = text.split()[1:]
            nums = "all" if (not rest or rest[0].lower() == "all") else {int(x) for x in re.findall(r"\d+", " ".join(rest))}
            post_replies(issue, nums)
        elif first == "/edit":
            m = re.match(r"/edit\s+(\d+)\s+(.+)", text, re.S)
            if not m:
                gh.comment(n, "Use: `/edit 2 your reply text`")
                return
            meta = gh.read_meta(issue)
            for it in meta.get("items", []):
                if it["n"] == int(m.group(1)):
                    it["reply"] = m.group(2).strip()[:500]
            body = re.sub(rf"(\*\*{m.group(1)}\.\*\*.*?\nReply: )[^\n]*", lambda x: x.group(1) + m.group(2).strip(),
                          issue["body"], count=1, flags=re.S)
            gh.update_issue(n, body=gh.write_meta(body, meta))
            gh.comment(n, f"Reply {m.group(1)} updated. Approve when ready.")
        elif first == "/skip":
            gh.update_issue(n, state="closed", state_reason="not_planned")


def cmd_refresh_ig():
    from . import instagram
    token, expires = instagram.refresh_token()
    if not token:
        log("This Instagram token type does not expire; nothing to refresh.")
        return
    print(f"::add-mask::{token}")
    path = os.environ.get("TOKEN_FILE")
    if path:
        with open(path, "w") as f:
            f.write(token)
    log(f"Instagram token refreshed, valid for {int(expires or 0) // 86400} days")


def cmd_check():
    """Test every connection and report the result as a GitHub issue."""
    cfg = load_config()
    rows = []

    def probe(name, secret, fn):
        if not os.environ.get(secret):
            rows.append(f"- ⚪ **{name}**: secret `{secret}` not set yet")
            return
        try:
            rows.append(f"- ✅ **{name}**: {fn()}")
        except Exception as e:  # noqa: BLE001
            rows.append(f"- ❌ **{name}**: {str(e)[:300]}")

    from . import llm
    probe("Gemini (scripts)", "GEMINI_API_KEY",
          lambda: "replied: " + llm.generate("Reply with the single word OK.", cfg, want_json=False)[:20])
    probe("Pixabay (footage)", "PIXABAY_API_KEY", lambda: f"{len(footage.pixabay('rocket launch'))} clips found")
    probe("Pexels (footage)", "PEXELS_API_KEY", lambda: f"{len(footage.pexels('rocket launch'))} clips found")
    probe("YouTube trends key", "YOUTUBE_API_KEY",
          lambda: f"{len(trends.youtube_popular('US', '28', 5))} trending videos read")

    def yt():
        from . import youtube
        c = youtube.client()
        ch = c.channels().list(part="snippet", mine=True).execute()["items"][0]["snippet"]
        return f"signed in as channel **{ch['title']}** {ch.get('customUrl', '')}"
    probe("YouTube channel login", "YOUTUBE_REFRESH_TOKEN", yt)

    def ig():
        from . import instagram
        kind = "Instagram Login token" if instagram._is_ig_login() else "Facebook/system-user token"
        return f"signed in as **@{instagram.username()}** (account id {instagram.user_id()}, {kind})"
    probe("Instagram login", "INSTAGRAM_ACCESS_TOKEN", ig)
    def fb():
        from . import facebook
        name, fans = facebook.page_name()
        return f"Page **{name}** ({fans} followers); Reels will post here"
    probe("Facebook Page", "FACEBOOK_PAGE_ID", fb)
    probe("GitHub token for renewing Instagram", "GH_PAT", lambda: "set")

    body = "Result of the connection check:\n\n" + "\n".join(rows)
    print(body)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    gh.create_issue(f"Connection check {stamp}", body, [])


def cmd_trends():
    cfg = load_config()
    items = trends.collect(cfg)
    print(trends.report_markdown(items))


def cmd_stats():
    """Snapshot followers, posts and views per platform into state/stats.json (Dubai date).
    The Growth desk dashboard copies these rows into its daily log."""
    import datetime as _dt
    import json
    from zoneinfo import ZoneInfo
    from . import instagram
    cfg = load_config()
    day = _dt.datetime.now(ZoneInfo("Asia/Dubai")).date().isoformat()
    snap = {}
    try:
        handle = cfg["channel"].get("youtube_handle", "").lstrip("@")
        r = http("GET", "https://www.googleapis.com/youtube/v3/channels",
                 params={"part": "statistics", "forHandle": handle, "key": env("YOUTUBE_API_KEY")})
        st = r.json()["items"][0]["statistics"]
        snap["YouTube"] = {"followers": int(st.get("subscriberCount", 0)), "posts": int(st.get("videoCount", 0)),
                           "views": int(st.get("viewCount", 0))}
    except Exception as e:  # noqa: BLE001
        log("YouTube stats failed:", str(e)[:200])
    try:
        uid = instagram.user_id()
        me = instagram._get(uid, fields="followers_count,media_count")
        row = {"followers": int(me.get("followers_count", 0)), "posts": int(me.get("media_count", 0))}
        views = 0
        for m in instagram._try(f"{uid}/media", fields="id,media_type", limit=100).get("data", []):
            ins = instagram._try(f"{m['id']}/insights", metric="views").get("data", [])   # needs instagram_manage_insights
            views += sum(int((v.get("values") or [{}])[0].get("value", 0)) for v in ins)
        row["views"] = views
        snap["Instagram"] = row
    except Exception as e:  # noqa: BLE001
        log("Instagram stats failed:", str(e)[:200])
    if os.environ.get("FACEBOOK_PAGE_ID"):
        try:
            from . import facebook
            tok = facebook.page_token()
            pg = http("GET", f"{facebook.GRAPH}/{facebook.page_id()}",
                      params={"fields": "followers_count", "access_token": tok}).json()
            vids = http("GET", f"{facebook.GRAPH}/{facebook.page_id()}/video_reels",
                        params={"fields": "id", "limit": 100, "access_token": tok}).json().get("data", [])
            views = 0
            for v in vids:
                ins = http("GET", f"{facebook.GRAPH}/{v['id']}/video_insights",
                           params={"metric": "fb_reels_total_plays", "access_token": tok}).json().get("data", [])
                views += sum(int((x.get("values") or [{}])[0].get("value", 0) or 0) for x in ins)
            snap["Facebook"] = {"followers": int(pg.get("followers_count", 0) or 0), "posts": len(vids), "views": views}
        except Exception as e:  # noqa: BLE001
            log("Facebook stats failed:", str(e)[:200])
    if not snap:
        return
    path = ROOT / "state" / "stats.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[day] = snap
    path.write_text(json.dumps(dict(sorted(data.items())[-400:]), indent=1), encoding="utf-8")
    log("Stats:", json.dumps(snap))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"recap-post": cmd_recap_post, "quick-preview": lambda: __import__("autopilot.quick", fromlist=["x"]).preview(load_config()), "generate": cmd_generate, "score": cmd_score, "preview": cmd_preview, "chat": cmd_chat, "post": lambda: cmd_post(sys.argv[2] if len(sys.argv) > 2 else None),
     "comments": cmd_comments, "command": cmd_command, "refresh-ig": cmd_refresh_ig,
     "trends": cmd_trends, "check": cmd_check, "stats": cmd_stats}.get(cmd, lambda: sys.exit(__doc__))()


if __name__ == "__main__":
    main()
