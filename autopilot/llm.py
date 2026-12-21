"""Free LLM access through the Gemini API free tier (Google AI Studio key)."""
import json
import os
import re
import time

from .common import env, http, log


def _claude(prompt, cfg, want_json):
    """Claude via the official Anthropic SDK (only used when ANTHROPIC_API_KEY is set)."""
    import anthropic
    client = anthropic.Anthropic()
    model = cfg["llm"].get("claude_model", "claude-sonnet-5-5")
    text_prompt = prompt + ("\n\nReturn only valid JSON, with no other text." if want_json else "")
    with client.messages.stream(model=model, max_tokens=32000,
                                messages=[{"role": "user", "content": text_prompt}]) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    text = "".join(b.text for b in msg.content if b.type == "text")
    log(f"Claude {model}: {msg.usage.input_tokens} in / {msg.usage.output_tokens} out tokens")
    return parse_json(text) if want_json else text.strip()


def generate(prompt, cfg, want_json=True, temperature=0.9, role=None):
    """role picks the provider from llm.roles in config.yaml ("claude" or "gemini").
    Claude is used only when ANTHROPIC_API_KEY is set; otherwise everything runs on Gemini."""
    provider = (cfg["llm"].get("roles") or {}).get(role or "", cfg["llm"].get("provider", "gemini"))
    if provider == "claude" and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _claude(prompt, cfg, want_json)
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
