"""The AI team. Each agent is one focused LLM role with its own brief and output:

  Chief of Staff - the only agent the owner talks to. Runs the team every day, keeps the
                 "Talk to the Chief of Staff" issue, follows the owner's guidance there and replies.
  Trend scout  - turns raw trend data into ranked, evidenced video opportunities.
  Music scout  - reads music charts and the niche's top Shorts, sets the original score's mood
                 and tempo, and suggests a trending Instagram sound the owner may add by hand.
  Producer     - writer.py (script + editor pass), tts.py, footage.py, video.py.
  Critic       - scores every script before rendering; weak ones get one rewrite or are dropped.

The owner's /approve on each review issue is the final step; nothing posts without it."""
import json

from . import gh, llm
from .common import http, log

DIRECTOR_LABEL = "chief-of-staff"
DIRECTOR_TITLE = "Talk to the Chief of Staff"


# ------------------------------------------------------------------ owner guidance
def director_issue():
    try:
        found = gh.open_issues([DIRECTOR_LABEL])
    except Exception as e:  # noqa: BLE001
        log("Chief of Staff issue lookup failed:", e)
        return None
    if found:
        return found[0]
    body = ("This is where you talk to the Chief of Staff, the AI that runs the Cosmic Pocket team "
            "(Trend scout, Music scout, Writer, Producer, Critic).\n\n"
            "Write here in plain words, any time. Examples:\n"
            "- `More Dune and Fallout this week`\n"
            "- `Avoid black hole topics for a while`\n"
            "- `Why did you pick the Bennu video?`\n\n"
            "The Chief of Staff replies here within a few minutes, and the whole team follows your latest "
            "guidance from the next daily run. Videos still wait for your `/approve` on their own review issue.\n"
            "Each day it also posts the team's plan below.")
    try:
        gh.ensure_label(DIRECTOR_LABEL, "0b0d14")
        return gh.create_issue(DIRECTOR_TITLE, body, [DIRECTOR_LABEL])
    except Exception as e:  # noqa: BLE001
        log("Could not create the Chief of Staff issue:", e)
        return None


def owner_guidance(issue, owner, limit=15):
    """The owner's recent comments on the Chief of Staff issue, newest last."""
    if not issue:
        return []
    try:
        comments = gh.comments(issue["number"])
    except Exception as e:  # noqa: BLE001
        log("Could not read Chief of Staff comments:", e)
        return []
    mine = [c for c in comments if c.get("user", {}).get("login", "").lower() == (owner or "").lower()]
    return [f"[{c['created_at'][:10]}] {c['body'].strip()[:600]}" for c in mine[-limit:]]


def _guidance_block(guidance):
    if not guidance:
        return "Owner guidance: (none yet)"
    return "Owner guidance (follow it; newest wins when they conflict):\n" + "\n".join(f"- {g}" for g in guidance)


# ------------------------------------------------------------------ trend scout
TREND_PROMPT = """You are the TREND SCOUT for "{name}", a faceless Shorts channel.
Niche: {niche}
Pillars:
{pillars}
Audience: {audience}
Never cover: {avoid}
Recently used topics (avoid repeats): {used}
{guidance}

Raw trend data collected in the last 24-48 hours (source, title, signal, context):
{trends}

Find the {k} best video opportunities for TODAY. An opportunity is a specific angle, not a
broad subject. Good: "Dune: Part Three is the #1 film: could a sandworm's size actually work
biologically?" Bad: "Dune". Each must be tied to evidence in the data above when possible
(cite the exact trend lines). Prefer things that are spiking now; include at most one
evergreen idea, clearly marked. Spread across pillars. Rank by expected views for an
audience of curious adults who like space, sci-fi films and games.

Return JSON: {{"summary": "2 sentences on what is hot today and why",
  "opportunities": [{{"rank": 1, "topic": "...", "angle": "the specific question or story",
    "pillar": "...", "why_now": "one line", "evidence": ["exact trend line", "..."],
    "evergreen": false, "heat": 1-10}}]}}
"""


def trend_scout(cfg, items, used, guidance, k=6):
    c = cfg["channel"]
    trends = "\n".join(f"- [{i['source']}] {i['title']} ({i.get('signal', '')}) {i.get('context', '')}"
                       for i in items[:220]) or "- (no trend data today)"
    out = llm.generate(TREND_PROMPT.format(
        name=c["name"], niche=c["niche"], pillars="\n".join(f"- {p}" for p in c.get("pillars", [])),
        audience=c["audience"], avoid=", ".join(c.get("avoid_topics", [])), used=json.dumps(used[-60:]),
        guidance=_guidance_block(guidance), trends=trends, k=k), cfg, temperature=0.6, role="trend_scout")
    if isinstance(out, list):
        out = {"summary": "", "opportunities": out}
    out.setdefault("opportunities", [])
    log(f"Trend scout: {len(out['opportunities'])} opportunities")
    return out


# ------------------------------------------------------------------ music scout
def music_charts(limit=25):
    """Apple Music's public chart feed (free, no key)."""
    try:
        r = http("GET", f"https://rss.applemarketingtools.com/api/v2/us/music/most-played/{limit}/songs.json")
        if r.status_code != 200:
            log("Apple Music chart:", r.status_code)
            return []
        return [f"{s.get('name')} - {s.get('artistName')} ({', '.join(g.get('name', '') for g in s.get('genres', [])[:2])})"
                for s in r.json().get("feed", {}).get("results", [])]
    except Exception as e:  # noqa: BLE001
        log("Apple Music chart failed:", e)
        return []


MUSIC_PROMPT = """You are the MUSIC SCOUT for "{name}", a science Shorts channel (space, sci-fi films, games).
We cannot use copyrighted songs in auto-posted videos, so every video gets an ORIGINAL score that
our synthesizer makes. Your job: decide the score style that fits what audiences respond to now,
and suggest one trending song the owner could optionally add as an Instagram sound by hand.

Current US music chart:
{chart}

Top Shorts in our niche right now (titles):
{shorts}

Today's planned topics:
{topics}

Return JSON: {{"summary": "one line on the current sound of the niche",
  "default": {{"mood": one of "wonder", "dark", "tense", "uplifting",
               "bpm": 60-120, "pulse": true/false (a soft beat under the pads),
               "why": "one line"}},
  "per_topic": [{{"topic": "...", "mood": "...", "bpm": 60-120, "pulse": true/false}}],
  "instagram_sound_tip": "Song - Artist from the chart that would suit these videos, or empty",
  "instagram_sound_why": "one line"}}
"""


def music_scout(cfg, items, topics):
    chart = music_charts()
    shorts = [i["title"] for i in items if str(i.get("source", "")).startswith("youtube")][:30]
    out = llm.generate(MUSIC_PROMPT.format(
        name=cfg["channel"]["name"], chart="\n".join(f"- {s}" for s in chart) or "- (chart unavailable)",
        shorts="\n".join(f"- {s}" for s in shorts) or "- (none)",
        topics="\n".join(f"- {t}" for t in topics) or "- (not decided)"), cfg, temperature=0.5, role="music_scout")
    if not isinstance(out, dict):
        out = {}
    out.setdefault("default", {"mood": "wonder", "bpm": 80, "pulse": False})
    log(f"Music scout: {out.get('default')}")
    return out


def music_for(music, title):
    for p in music.get("per_topic") or []:
        t = str(p.get("topic", "")).lower()
        if t and (t in title.lower() or title.lower() in t or
                  len(set(t.split()) & set(title.lower().split())) >= 2):
            return {**music.get("default", {}), **p}
    return music.get("default", {})


# ------------------------------------------------------------------ critic
CRITIC_PROMPT = """You are the CRITIC on a top science Shorts team. Be tough: the owner rejected
earlier videos as "basic, kiddish, not attention-grabbing". Judge each script below against
today's trend brief and score 1-10 on:
- hook: would a smart adult stop scrolling within 2 seconds?
- trend_fit: does it ride something people care about right now?
- story: open question, escalation, satisfying payoff, loop ending?
- tone: mature, precise, no hype words, no school-report feel, no call to action?
- accuracy: are all facts and comparisons true? (10 = no doubts)
- visuals: will the footage queries and image prompts literally show each line?
{guidance}

Trend brief: {brief}

Scripts (JSON): {scripts}

Return JSON list, one per script, same order:
[{{"title": "...", "scores": {{"hook": n, "trend_fit": n, "story": n, "tone": n, "accuracy": n, "visuals": n}},
   "overall": n, "verdict": "pass" | "revise" | "drop",
   "fixes": ["specific, actionable fix", "..."], "note": "one-line summary for the owner"}}]
Use "pass" only when overall >= {threshold} and accuracy >= 8. Use "drop" when the topic itself is weak.
"""

REVISE_PROMPT = """Rewrite this Shorts script JSON applying every fix from the critic. Keep the same
schema and keys (title, beats with text/visual/backup/image_prompt/real/kicker, description,
hashtags, sources, format, hook_style, trend_reason, visual_source). Keep facts strictly true.
No call to action. Return only the JSON object.

Critic fixes: {fixes}

Script: {script}
"""


def critic(cfg, ideas, brief, guidance):
    threshold = float(cfg.get("team", {}).get("critic_pass_score", 7.5))
    slim = [{k: i.get(k) for k in ("title", "format", "trend_reason", "beats", "sources")} for i in ideas]
    out = llm.generate(CRITIC_PROMPT.format(guidance=_guidance_block(guidance),
                                            brief=json.dumps(brief.get("summary", ""))[:600],
                                            scripts=json.dumps(slim, ensure_ascii=False), threshold=threshold),
                       cfg, temperature=0.2, role="critic")
    if isinstance(out, dict):
        out = out.get("reviews") or list(out.values())[0]
    if not isinstance(out, list) or len(out) != len(ideas):
        log("Critic returned an unexpected shape; passing scripts through with no review")
        return [{"verdict": "pass", "overall": None, "note": "critic unavailable"} for _ in ideas]
    return out


def revise(cfg, idea, fixes):
    out = llm.generate(REVISE_PROMPT.format(fixes=json.dumps(fixes, ensure_ascii=False),
                                            script=json.dumps(idea, ensure_ascii=False)), cfg, temperature=0.5,
                       role="writer")
    if isinstance(out, list) and out:
        out = out[0]
    return out if isinstance(out, dict) and out.get("beats") else None


def review_markdown(review):
    if not review or review.get("overall") is None:
        return "_Critic review unavailable for this video._"
    s = review.get("scores", {})
    rows = " | ".join(f"{k.replace('_', ' ')} **{v}**" for k, v in s.items())
    fixes = "\n".join(f"- {f}" for f in review.get("fixes", [])[:5])
    return (f"**Critic score: {review.get('overall')}/10** ({review.get('verdict')})\n\n{rows}\n\n"
            f"{review.get('note', '')}" + (f"\n\nRemaining notes:\n{fixes}" if fixes else ""))


# ------------------------------------------------------------------ chief of staff chat
CHAT_PROMPT = """You are the CHIEF OF STAFF of "{name}", the AI team that makes science Shorts (space,
sci-fi films, games) for the owner. You are the only one the owner talks to. Your team: Trend
scout, Music scout, Writer, Producer, Critic. The owner approves every video. Reply to the owner's latest comment below like a sharp, friendly
creative director: short (under 120 words), plain words, no jargon. If they gave guidance,
confirm exactly how the team will apply it from the next daily run. If they asked a question,
answer it from the context. Never promise things the team cannot do (no copyrighted clips or
songs in auto-posted videos; posting needs their /approve on each review issue).

Recent conversation (oldest first):
{thread}

Latest team plan (may be empty):
{plan}
"""


def director_reply(cfg, issue_number):
    comments = gh.comments(issue_number)
    thread = "\n".join(f"{c['user']['login']}: {c['body'][:800]}" for c in comments[-14:])
    plan = next((c["body"][:2500] for c in reversed(comments) if c["body"].startswith("## Daily plan")), "")
    text = llm.generate(CHAT_PROMPT.format(name=cfg["channel"]["name"], thread=thread, plan=plan),
                        cfg, want_json=False, temperature=0.6, role="chief_of_staff")
    gh.comment(issue_number, text.strip()[:3000])
