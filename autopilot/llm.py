"""Free LLM access through the Gemini API free tier (Google AI Studio key)."""
import json
import os
import re
import time

from .common import ROOT, env, http, log

# US dollars per million tokens (input, output), from Anthropic's price list
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50), "claude-opus-5-5": (4.0, 20.0)}
_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "images": 0}


def record_usage(model, usage):
    """Add one Claude call to today's spend, saved by save_usage() at the end of the run."""
    pin, pout = PRICES.get(model, (2.0, 10.0))
    i, o = int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)
    _usage["calls"] += 1
    _usage["input_tokens"] += i
    _usage["output_tokens"] += o
    _usage["usd"] += (i * pin + o * pout) / 1e6


def count_image():
    _usage["images"] += 1


def save_usage():
    """Merge this run's spend into state/usage.json, one entry per Dubai date (the owner's time zone).
    The daily-run and Chief of Staff workflows commit it; the dashboard shows it."""
    if not _usage["calls"] and not _usage["images"]:
        return
    import datetime as dt
    from zoneinfo import ZoneInfo
    day = dt.datetime.now(ZoneInfo("Asia/Dubai")).date().isoformat()
    path = ROOT / "state" / "usage.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    row = data.setdefault(day, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "images": 0})
    for k, v in _usage.items():
        row[k] = round(row.get(k, 0) + v, 4) if k == "usd" else row.get(k, 0) + v
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(sorted(data.items())[-120:]), indent=1), encoding="utf-8")
    # this run's own spend, kept apart so runs that don't commit state to main (previews, tests, one-offs)
    # can still add it to main's total with scripts/add_usage_to_main.py
    run = ROOT / "state" / "usage-run.json"
    prev = json.loads(run.read_text(encoding="utf-8")) if run.exists() else {}
    r2 = prev.setdefault(day, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "images": 0})
    for k, v in _usage.items():
        r2[k] = round(r2.get(k, 0) + v, 4) if k == "usd" else r2.get(k, 0) + v
    run.write_text(json.dumps(prev, indent=1), encoding="utf-8")
    log(f"Spend this run: ${_usage['usd']:.3f} ({_usage['calls']} Claude calls, {_usage['images']} AI images)")
    for k in _usage:
        _usage[k] = 0


import atexit  # noqa: E402
atexit.register(save_usage)


def _claude(prompt, cfg, want_json, role=None):
    """Claude via the official Anthropic SDK (only used when ANTHROPIC_API_KEY is set)."""
    import anthropic
    client = anthropic.Anthropic()
    model = cfg["llm"].get("claude_model", "claude-sonnet-5-5")
    text_prompt = prompt + ("\n\nReturn only valid JSON, with no other text." if want_json else "")
    effort = (cfg["llm"].get("effort") or {}).get(role or "", "medium")
    with client.messages.stream(model=model, max_tokens=32000, output_config={"effort": effort},
                                messages=[{"role": "user", "content": text_prompt}]) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    text = "".join(b.text for b in msg.content if b.type == "text")
    log(f"Claude {model}: {msg.usage.input_tokens} in / {msg.usage.output_tokens} out tokens")
    record_usage(model, msg.usage)
    return parse_json(text) if want_json else text.strip()


def generate(prompt, cfg, want_json=True, temperature=0.9, role=None):
    """role picks the provider from llm.roles in config.yaml ("claude" or "gemini").
    Claude is used only when ANTHROPIC_API_KEY is set; otherwise everything runs on Gemini."""
    provider = (cfg["llm"].get("roles") or {}).get(role or "", cfg["llm"].get("provider", "gemini"))
    if provider == "claude" and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _claude(prompt, cfg, want_json, role)
        except Exception as e:  # noqa: BLE001  fall back to the free model rather than lose the day
            log(f"Claude failed for {role}, using Gemini instead:", str(e)[:300])
    model = cfg["llm"].get("model", "gemini-flash-latest")
    key = env("GEMINI_API_KEY")
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if want_json:
        body["generationConfig"]["responseMimeType"] = "application/json"
    models = [model] + [m for m in cfg["llm"].get("fallback_models", ["gemini-flash-lite-latest"]) if m != model]
    for attempt in range(6):
        # free tier is often briefly overloaded (503) or rate limited (429): wait and retry,
        # switching to a lighter model for the last attempts
        m = models[min(len(models) - 1, attempt // 4)]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        r = http("POST", url, json=body, headers={"x-goog-api-key": key}, timeout=180)
        if r.status_code not in (429, 500, 502, 503, 504):
            break
        log(f"Gemini {m} busy ({r.status_code}), retrying")
        time.sleep(min(90, 10 * 2 ** attempt))
    if r.status_code != 200:
        raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:500]}")
    data = r.json()
    try:
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise RuntimeError(f"Gemini returned no text: {json.dumps(data)[:500]}")
    if not want_json:
        return text.strip()
    return parse_json(text)


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if m:
            return json.loads(m.group(1))
        log("Could not parse LLM JSON:", text[:400])
        raise


def pick_images(beat_text, thumbs, cfg):
    """Picture editor: a cheap Claude vision model ranks candidate thumbnails (JPEG bytes) by how
    literally they show the spoken line. Returns indices of fitting images, best first; None when
    unavailable (caller keeps its own order)."""
    if not os.environ.get("ANTHROPIC_API_KEY") or not thumbs:
        return None
    import base64
    import anthropic
    content = []
    for i, b in enumerate(thumbs):
        content.append({"type": "text", "text": f"Image {i}:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.standard_b64encode(b).decode()}})
    content.append({"type": "text", "text": (
        f'A narrator says: "{beat_text}"\n'
        "Which images would a careful documentary editor put on screen during this line? An image "
        "fits only if it clearly shows the thing being talked about (the right object, place or "
        "event), not just something from the same field. Reject charts, diagrams with text, logos, "
        "posters, people's faces unless the line is about that person, and anything misleading. "
        'Return only JSON: {"fit": [indices of fitting images, best first]}')})
    try:
        client = anthropic.Anthropic()
        vmodel = cfg["llm"].get("vision_model", "claude-haiku-5-5")
        msg = client.messages.create(model=vmodel, max_tokens=2000,
                                     output_config={"effort": "low"},
                                     messages=[{"role": "user", "content": content}])
        record_usage(vmodel, msg.usage)
        text = "".join(b.text for b in msg.content if b.type == "text")
        fit = parse_json(text).get("fit", [])
        return [int(i) for i in fit if 0 <= int(i) < len(thumbs)]
    except Exception as e:  # noqa: BLE001
        log("Picture editor unavailable:", str(e)[:200])
        return None
