"""Pick today's topics from the trend list and write Shorts scripts."""
import json

from . import llm
from .common import log

PROMPT = """You run a faceless YouTube Shorts / Instagram Reels channel.

Channel: {name}
Niche: {niche}
Content pillars (spread today's videos across them, about 60% on the first):
{pillars}
Audience: {audience}
Tone: {tone}
Never cover: {avoid}
Topics already used recently (do not repeat): {used}

Here is what is trending right now (source, title, signal):
{trends}

Task: choose the {n} best video ideas for TODAY. Each must fit the niche. Prefer an
idea that rides a current trend, but an evergreen niche idea is fine when no trend fits.
Every fact must be true and checkable; if you are unsure of a fact, pick another idea.
Do not mention real private individuals. Do not copy anyone's video. For films, discuss only
the science; never quote dialogue or describe using clips. Never give medical or diet advice.

Use a DIFFERENT format for each video, and vary the hook style, so the channel never
feels templated. Formats to choose from: news explainer, "what would happen if",
myth vs fact, countdown of 3, scale comparison, question and answer, "look up tonight" guide,
history moment. Name the real source (NASA, ESA, a journal) inside the script.

For each idea write a voiceover script of about {words} words ({seconds} seconds):
- First sentence is the hook: a surprising claim or question, under 12 words.
- Short spoken sentences. No emojis, hashtags, stage directions or speaker labels.
- End with: "{cta}"

Return JSON: a list of {n} objects with keys
  "title": YouTube title under 70 characters, no clickbait lies,
  "format": which format you used,
  "trend_reason": one line on why this is timely,
  "script": the voiceover text,
  "description": 2-3 sentence video description,
  "hashtags": list of up to {tags} hashtags without the # sign, include "shorts",
  "footage_queries": list of 8-10 short stock-footage search terms in script order, one per
     sentence. Each must literally show what that sentence talks about, 1-3 concrete nouns
     ("rocket launch", "desert sand dunes", "human heart model"), never abstract words,
  "visual_source": "nasa" for space topics, "stock" for everything else,
  "sources": list of 1-3 URLs or reference names that back the facts.
"""


def pick_and_write(cfg, trend_items, used_topics):
    c, ct = cfg["channel"], cfg["content"]
    n = int(ct.get("videos_per_day", 3))
    seconds = int(ct.get("target_seconds", 40))
    trends = "\n".join(f"- [{i['source']}] {i['title']} ({i.get('signal','')}) {i.get('context','')}"
                       for i in trend_items[:120]) or "- (no trend data today; use evergreen niche ideas)"
    prompt = PROMPT.format(
        name=c["name"], niche=c["niche"], pillars="\n".join(f"- {p}" for p in c.get("pillars", [])) or "- the niche", audience=c["audience"], tone=c["tone"],
        avoid=", ".join(c.get("avoid_topics", [])), used=json.dumps(used_topics[-60:]),
        trends=trends, n=n, words=int(seconds * 2.6), seconds=seconds,
        cta=c.get("call_to_action", ""), tags=ct.get("hashtags_max", 5))
    ideas = llm.generate(prompt, cfg)
    if isinstance(ideas, dict):
        ideas = ideas.get("ideas") or ideas.get("videos") or list(ideas.values())[0]
    cleaned = []
    for i in ideas[:n]:
        if not i.get("script") or not i.get("title"):
            continue
        i["hashtags"] = [h.lstrip("#").replace(" ", "") for h in i.get("hashtags", [])][: ct.get("hashtags_max", 5)]
        i["footage_queries"] = i.get("footage_queries") or [c["niche"]]
        cleaned.append(i)
    log(f"LLM wrote {len(cleaned)} scripts")
    return cleaned


REPLY_PROMPT = """You manage replies for the {platform} channel "{name}" (niche: {niche}, tone: {tone}).
Write a short, friendly, human reply to each viewer comment below. Rules:
- 1-2 sentences, under 200 characters. No links. At most one emoji.
- Thank genuine praise briefly; answer questions accurately; if unsure say so.
- For spam, hate, scams, or anything you should not answer, set "skip": true.
- Never promise anything, never share personal info, never argue.

Video title for context is given with each comment.
Comments (JSON): {comments}

Return JSON list of objects: {{"id": <same id>, "reply": "<text>", "skip": <true|false>}}
"""


def draft_replies(cfg, platform, comments):
    if not comments:
        return []
    c = cfg["channel"]
    out = llm.generate(REPLY_PROMPT.format(platform=platform, name=c["name"], niche=c["niche"],
                                           tone=c["tone"], comments=json.dumps(comments, ensure_ascii=False)),
                       cfg, temperature=0.6)
    return [o for o in out if isinstance(o, dict) and o.get("id") and not o.get("skip") and o.get("reply")]
