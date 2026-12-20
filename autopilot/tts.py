"""Voiceover with word timings (free Microsoft Edge neural voices, espeak fallback)."""
import asyncio
import re
import subprocess

from .common import log


async def _edge(text, voice, rate, mp3_path):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    with open(mp3_path, "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append({"word": chunk["text"], "start": start,
                              "end": start + chunk["duration"] / 1e7})
    return words


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", str(path)])
    return float(out.strip())


def _espeak(text, wav_path):
    subprocess.run(["espeak-ng", "-v", "en-us", "-s", "165", "-w", str(wav_path), text], check=True)
    total = duration(wav_path)
    tokens = text.split()
    weights = [len(re.sub(r"\W", "", t)) + 2 for t in tokens]
    scale, t, words = total / sum(weights), 0.0, []
    for tok, w in zip(tokens, weights):
        words.append({"word": tok, "start": t, "end": t + w * scale})
        t += w * scale
    return words


def synthesize(text, cfg, out_base):
    v = cfg["voice"]
    if v.get("engine", "edge") == "edge":
        try:
            mp3 = f"{out_base}.mp3"
            words = asyncio.run(_edge(text, v["voice"], v.get("rate", "+0%"), mp3))
            if words:
                return mp3, words
            log("Edge TTS returned no word timings, falling back to espeak")
        except Exception as e:  # noqa: BLE001
            log("Edge TTS failed, falling back to espeak:", e)
    wav = f"{out_base}.wav"
    return wav, _espeak(text, wav)
