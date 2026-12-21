"""Voiceover with word timings (free Microsoft Edge neural voices, espeak fallback)."""
import asyncio
import re
import subprocess

from .common import log


async def _edge(text, voice, rate, pitch, mp3_path):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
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


def _even_timings(text, total):
    """Estimate word timings from the audio length when the engine gives none."""
    tokens = text.split()
    weights = [len(re.sub(r"\W", "", t)) + 2 + (4 if re.search(r"[.!?]$", t) else 0) for t in tokens]
    scale, t, words = total / sum(weights), 0.0, []
    for tok, w in zip(tokens, weights):
        words.append({"word": tok, "start": t, "end": t + w * scale * 0.85})
        t += w * scale
    return words


def synthesize(text, cfg, out_base):
    v = cfg["voice"]
    if v.get("engine", "edge") == "edge":
        voices = [v["voice"]] + [x for x in v.get("fallback_voices", []) if x != v["voice"]]
        for voice in voices:
            try:
                mp3 = f"{out_base}.mp3"
                words = asyncio.run(_edge(text, voice, v.get("rate", "+0%"), v.get("pitch", "+0Hz"), mp3))
                if words:
                    return mp3, words
                if duration(mp3) > 1:
                    log(f"{voice} gave no word timings; estimating them")
                    return mp3, _even_timings(text, duration(mp3))
            except Exception as e:  # noqa: BLE001
                log(f"Edge TTS voice {voice} failed:", e)
        log("All Edge voices failed, falling back to espeak")
    wav = f"{out_base}.wav"
    return wav, _espeak(text, wav)
