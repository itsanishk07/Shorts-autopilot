"""Pick today's topics from the trend list and write Shorts scripts."""
import json
import re

from . import llm
from .common import log

PROMPT = """You are the head writer of "{name}", a faceless science Shorts channel that is aiming
for the craft level of the best documentary Shorts on YouTube: calm authority, real
substance, and a story that makes people stay to the last second. Adults watch this channel.

Niche: {niche}
Content pillars (use a DIFFERENT pillar for each of today's videos):
{pillars}
Audience: {audience}
Voice: {tone}
Never cover: {avoid}
Topics already used recently (do not repeat): {used}
{forced}
Trending right now (source, title, signal):
{trends}

Choose the {n} most INTERESTING ideas for TODAY. Be picky. Run every idea through this test
and drop it unless it passes all four:
  a) A smart 25-year-old who loves sci-fi and games would stop scrolling for the first line.
  b) It has tension: a mystery, a danger, a contradiction, a "that can't be right", or a story
     with stakes. A neat fact about an instrument or a definition is NOT enough.
  c) It hands the viewer something they will repeat to a friend.
  d) It is not the obvious, overdone version (skip "black holes are dense", "space is big").
Strong examples of the level we want: "Interstellar's Miller's planet: could a world really
run 7 years per hour?", "The 72-second signal from 1977 nobody has explained", "In a game
where the sun dies in 22 minutes, what would real astronomers see?", "Apollo 13 had 15
minutes of power left: the math that saved them". When a film, show or game is trending,
prefer it, but talk only about the science and real research behind it.
Every fact must be true and checkable. If you are not sure of a number, leave it out or pick
another idea. Comparisons must be accurate (a human hair is about 70 micrometres; do not say
"exactly" unless it is exact). No private individuals. For films and games, never quote
dialogue, describe using clips or gameplay, or retell the plot at length; the science is the
story. Never give medical or diet advice.

HOW A GREAT SHORT IS BUILT (follow this exactly):
1. HOOK, first line, at most 9 words, spoken in under 2 seconds. Drop the viewer into the single
   strangest, most concrete image or stake in the story. It must make sense with no context.
   Good: "Webb has a quarter of a million tiny doors." / "There is a planet where it rains glass,
   sideways." / "Your body makes 3.8 million cells every second."
   Banned openers: "Did you know", "Have you ever", "Imagine", "In this video", "Today we",
   "Meet", "Here's why", "So", a question that can be answered yes or no, the channel name.
2. OPEN LOOP, second line: raise the question the viewer now needs answered, and do not answer
   it yet ("And astronomers open and close them on purpose.").
3. ESCALATE, 3 to 5 beats: each beat adds one new concrete detail that makes it stranger or
   raises the stakes. Translate big numbers into a human-scale picture. Use real names
   (instrument, mission, team, journal) because specificity is what makes it feel adult.
4. PAYOFF, near the end: the most surprising detail of all, the thing people will repeat.
5. LAST LINE: short and resonant, at most 10 words, and written so it flows back into the hook
   when the Short loops. No call to action of any kind: never "follow", "subscribe", "like",
   "comment", "share", "save this", the channel name, "twice a day", "stay curious", "and that's".

STYLE: a calm, confident documentary narrator talking to one intelligent adult. Plain words,
short spoken sentences of 4 to 14 words, varied rhythm. Dry wit is welcome; awe comes from the
facts, not adjectives. Never use: mind-blowing, insane, incredible, amazing, miraculous,
pristine, mind-bending, jaw-dropping, unlock, secrets of the universe, buckle up, crazy, epic,
literally, game-changer. No emojis, hashtags, stage directions or speaker labels.
Total length about {words} words ({seconds} seconds). Use a different format for each video
(cold-open true story, "could this sci-fi actually happen", "what would happen if",
unsolved mystery, myth vs fact, countdown of 3, news explainer) and a different hook style for each.

VISUALS: write the script as 6 to 9 beats; each beat is one or two sentences and gets its own
shot. For each beat give a footage search query that LITERALLY shows what is being said and that
a photo library really has. Use 1-3 plain concrete nouns, the way a photo is captioned:
"Mars InSight lander", "Kevlar fabric", "knife blade", "Saturn rings", "Falcon 9 launch",
"tardigrade microscope", "desert sand dunes". For space topics use real NASA object, mission
and instrument names. No verbs, no adjectives like "cinematic", no abstract ideas, no jargon
that a photo would never be tagged with. Never ask for cartoons, illustrations, film or game
footage, or people's faces. "backup" is a broader query for the same beat ("Mars surface").
Also write an "image_prompt" for every beat: one vivid sentence describing a photorealistic,
cinematic shot that shows exactly what the line says (subject, setting, camera angle, light),
e.g. "extreme macro of a steel knife edge pressing slowly into glossy dark liquid, side light".
Never describe film or game characters, logos, real people, or text in the image. Set "real"
to true only when the beat names a specific real thing that has real photos (a spacecraft,
planet, instrument, place); otherwise false so the AI image is used.

Return JSON: a list of {n} objects with keys
  "title": YouTube title under 60 characters that creates curiosity without lying, no emojis,
  "format": the format used,
  "hook_style": one or two words naming the hook style,
  "trend_reason": one line on why this is timely,
  "beats": list of 6-9 objects {{"text": the spoken words for this beat,
            "visual": footage search query (1-4 concrete words),
            "backup": broader footage query,
            "image_prompt": cinematic photoreal image description for this beat,
            "real": true or false,
            "kicker": optional 1-3 word on-screen label for a key number or name in this beat
                      (e.g. "250,000 DOORS", "0.1 MM", "NIRSPEC"); use on 2-4 beats only, else ""}},
  "description": 2 sentences for the video description that add a fact not in the video and
     name the source, no call to action,
  "hashtags": list of up to {tags} hashtags without the # sign, include "shorts",
  "visual_source": "nasa" for space topics, "stock" for everything else,
  "sources": list of 1-3 URLs or reference names that back the facts.
"""

EDIT_PROMPT = """You are the ruthless story editor of a top science Shorts channel. Below are draft
scripts as JSON. Improve each one so it would hold an adult viewer to the final second:
- The first beat must be a hook of at most 9 words that is concrete, surprising and works with
  no context. If it is weak, generic, or starts with a banned opener ("Did you know", "Have you
  ever", "Imagine", "Meet", "In this video", "So"), rewrite it.
- The second beat must open a question that the video only answers near the end.
- It must sound natural spoken aloud by a person: no riddles, no abstract or poetic phrasing,
  no stacked technical nouns. A curious 15-year-old should follow every line on first hearing.
- Cut every filler word, every hype adjective and anything that sounds like a school report or
  an encyclopedia. Each beat must add something new. Keep the tone calm, mature and precise.
- Check every fact and comparison; remove or correct anything not strictly true.
- Remove any call to action, sign-off or channel mention. The last line must be at most 10
  words and should loop back into the hook.
- Keep the same JSON schema, keys and number of videos. Keep "visual", "backup", "image_prompt",
  "real" and "kicker"
  aligned with the beat they belong to; improve visual queries if they would not literally
  show the beat.

Drafts:
{drafts}

Return only the improved JSON list.
"""

CTA_RE = re.compile(r"\b(follow|subscribe|like and|comment below|share this|save this|twice a day|"
                    r"cosmic pocket|stay curious|see you|next video)\b", re.I)


def _beats(idea):
    beats = []
    for b in idea.get("beats") or []:
        if isinstance(b, str):
            b = {"text": b}
        text = " ".join(str(b.get("text", "")).split())
        if not text:
            continue
        # drop any sentence that is a call to action
        sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if s and not CTA_RE.search(s)]
        text = " ".join(sents).strip()
        if text:
            beats.append({"text": text, "visual": str(b.get("visual") or "").strip(),
                          "backup": str(b.get("backup") or "").strip(),
                          "image_prompt": str(b.get("image_prompt") or "").strip()[:400],
                          "real": b.get("real") not in (False, "false", "False", 0),
                          "kicker": str(b.get("kicker") or "").strip()[:28],
                          "clips": [int(x) for x in (b.get("clips") or []) if str(x).isdigit()][:2],
                          "files": [str(x) for x in (b.get("files") or [])][:2]})
    return beats


def _as_list(ideas):
    if isinstance(ideas, dict):
        if ideas.get("beats") or ideas.get("title"):   # one script returned on its own
            return [ideas]
        ideas = ideas.get("ideas") or ideas.get("videos") or ideas.get("scripts") or list(ideas.values())[0]
    return ideas if isinstance(ideas, list) else []


def pick_and_write(cfg, trend_items, used_topics, topic=None, n=None, brief=None, guidance=None):
    c, ct = cfg["channel"], cfg["content"]
    n = int(n or ct.get("videos_per_day", 3))
    seconds = int(ct.get("target_seconds", 38))
    trends = "\n".join(f"- [{i['source']}] {i['title']} ({i.get('signal','')}) {i.get('context','')}"
                       for i in trend_items[:120]) or "- (no trend data today; use evergreen niche ideas)"
    forced = (f"\nThe FIRST video must be about this exact topic, chosen by the channel owner: {topic}\n"
              "Never drop it: write it even if it fails the test below, and find its most gripping, "
              "true angle. If it asks for no narration, still write short on-screen lines as beats.\n"
              if topic else "")
    if brief and brief.get("opportunities"):
        forced += ("\nYour Trend scout ranked today's opportunities (use these, best first, one per video; "
                   "you may sharpen the angle):\n" + json.dumps(brief["opportunities"], ensure_ascii=False)[:6000] + "\n")
    if guidance:
        forced += "\nThe channel owner's guidance (follow it; newest wins):\n" + "\n".join(f"- {g}" for g in guidance) + "\n"
    prompt = PROMPT.format(
        name=c["name"], niche=c["niche"], pillars="\n".join(f"- {p}" for p in c.get("pillars", [])) or "- the niche",
        audience=c["audience"], tone=c["tone"], avoid=", ".join(c.get("avoid_topics", [])),
        used=json.dumps(used_topics[-60:]), forced=forced, trends=trends, n=n,
        words=int(seconds * 2.5), seconds=seconds, tags=ct.get("hashtags_max", 5))
    ideas = _as_list(llm.generate(prompt, cfg, role="writer"))
    if cfg["content"].get("editor_pass", True) and ideas:
        try:
            edited = _as_list(llm.generate(EDIT_PROMPT.format(drafts=json.dumps(ideas, ensure_ascii=False)),
                                           cfg, temperature=0.5, role="writer"))
            if len(edited) == len(ideas) and all(_beats(e) for e in edited):
                ideas = edited
                log("Editor pass rewrote the scripts")
        except Exception as e:  # noqa: BLE001  the first draft is still usable
            log("Editor pass failed, keeping drafts:", e)
    cleaned = [x for x in (clean_idea(cfg, i) for i in ideas[:n]) if x]
    log(f"LLM wrote {len(cleaned)} scripts")
    return cleaned


def clean_idea(cfg, i):
    """Normalise one script: beats, CTA stripping, derived script/footage fields."""
    beats = _beats(i)
    if len(beats) < 3 or not i.get("title"):
        return None
    i["beats"] = beats
    i["script"] = " ".join(b["text"] for b in beats)
    i["footage_queries"] = [b["visual"] or b["backup"] or cfg["channel"]["niche"][:40] for b in beats]
    i["hashtags"] = [h.lstrip("#").replace(" ", "") for h in i.get("hashtags", [])][: cfg["content"].get("hashtags_max", 5)]
    return i


REPLY_PROMPT = """You manage replies for the {platform} channel "{name}" (niche: {niche}, tone: {tone}).
Write a reply to each viewer comment below, the way a friendly person who runs the channel would. Rules:
- Short and casual, like texting a fan: 1-2 short sentences, under 200 characters.
- React to what they said first ("Right?", "Ha, love that"), then think out loud rather than give a sure answer:
  "maybe", "could be", "not sure though", "I've read that...". Leave room for them to be right.
- At most ONE fact, said simply. It must still be true: hedge the tone, never make things up.
- No lectures, no jargon, no corrections like "actually, the data shows". Contractions are good. At most one emoji.
- If someone asks whether you are a bot or AI, don't claim to be a person: say the channel uses AI tools to make videos.
- No links. Never promise anything, never share personal info, never argue.
- For spam, hate, scams, or anything you should not answer, set "skip": true.
Examples of the style:
  Comment: "Scientists believe a lot of them to be Dyson spheres" -> "Ha, honestly maybe? A few odd ones did turn up in 2024, but they could just be dusty galaxies in the way. Not sure anyone knows yet 👀"
  Comment: "Definitely should resolve this without destroying hubble." -> "Right? I think SpaceX even pitched a boost mission once. Maybe they'll try it someday, who knows."
  Comment: "SpaceX should bring it back for a museum" -> "Ooh that'd be amazing. Not sure anything could carry it down right now though, maybe Starship one day?"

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
