"""Free LLM access through the Gemini API free tier (Google AI Studio key)."""
import json
import re

from .common import env, http, log


def generate(prompt, cfg, want_json=True, temperature=0.9):
    model = cfg["llm"].get("model", "gemini-flash-latest")
    key = env("GEMINI_API_KEY")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if want_json:
        body["generationConfig"]["responseMimeType"] = "application/json"
    r = http("POST", url, json=body, headers={"x-goog-api-key": key}, timeout=120)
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
