"""Free LLM access through the Gemini API free tier (Google AI Studio key)."""
import json
import re
import time

from .common import env, http, log


def generate(prompt, cfg, want_json=True, temperature=0.9):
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
