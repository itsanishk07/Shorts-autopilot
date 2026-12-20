"""One-off probe: which free image generators answer from GitHub Actions?"""
import base64
import os
import time

import requests

key = os.environ.get("GEMINI_API_KEY", "")
r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                 headers={"x-goog-api-key": key}, timeout=60)
models = [m["name"] for m in r.json().get("models", [])]
print("MODELS:", [m for m in models if "image" in m or "imagen" in m or "flash" in m])
for m in [m for m in models if "image" in m and "imagen" not in m][:4]:
    body = {"contents": [{"parts": [{"text": "A cinematic photo of a knife edge pressing into dark liquid, vertical"}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}
    x = requests.post(f"https://generativelanguage.googleapis.com/v1beta/{m}:generateContent", json=body,
                      headers={"x-goog-api-key": key}, timeout=120)
    ok = "inlineData" in x.text
    print("GEMINI", m, x.status_code, "IMAGE" if ok else x.text[:300])
for m in [m for m in models if "imagen" in m][:2]:
    x = requests.post(f"https://generativelanguage.googleapis.com/v1beta/{m}:predict",
                      json={"instances": [{"prompt": "cinematic photo of saturn"}], "parameters": {"sampleCount": 1}},
                      headers={"x-goog-api-key": key}, timeout=120)
    print("IMAGEN", m, x.status_code, x.text[:200])
for url in ["https://image.pollinations.ai/prompt/cinematic%20photo%20of%20saturn?width=1080&height=1920&nologo=true&model=flux",
            "https://gen.pollinations.ai/image/cinematic%20photo%20of%20saturn?width=1080&height=1920&model=flux"]:
    t = time.time()
    try:
        x = requests.get(url, timeout=120)
        print("POLL", url[:40], x.status_code, x.headers.get("Content-Type"), len(x.content), round(time.time() - t), x.text[:200] if "image" not in x.headers.get("Content-Type", "") else "")
    except Exception as e:
        print("POLL", url[:40], "ERR", e)
