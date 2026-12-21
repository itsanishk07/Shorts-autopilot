"""Free, original sound design made from scratch with numpy: an ambient score that is
different for every video (no copyright claims possible), a low impact under the hook and
soft whooshes on the cuts."""
import random
import wave

import numpy as np

SR = 32000

# Minor-key cinematic progressions, as semitone offsets from the root for each chord voicing.
PROGRESSIONS = [
    [[0, 7, 12, 15, 19], [-4, 3, 8, 12, 15], [3, 10, 15, 19, 22], [-2, 5, 10, 14, 17]],   # i VI III VII
    [[0, 7, 12, 15, 19], [-2, 5, 10, 14, 17], [-4, 3, 8, 12, 15], [-5, 2, 7, 10, 14]],    # i VII VI v
    [[0, 7, 14, 15, 19], [-4, 3, 10, 12, 15], [0, 7, 14, 15, 19], [-7, 0, 7, 12, 17]],    # sus colours
]
ROOTS = [55.0, 58.27, 61.74, 65.41, 69.30, 73.42]   # A1 .. D2


def _write(path, x):
    x = np.clip(x, -1, 1)
    pcm = (x * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2 if x.ndim == 2 else 1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def _reverb(x, seconds=2.4, wet=0.45, seed=0):
    rng = np.random.default_rng(seed)
    n = int(SR * seconds)
    ir = rng.standard_normal(n) * np.exp(-np.linspace(0, 7, n))
    ir[0] = 0
    ir /= np.sqrt(np.sum(ir ** 2))
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return (1 - wet) * x + wet * y


def _pad_note(freq, t, rng):
    out = np.zeros_like(t)
    for detune in (-0.12, 0.0, 0.13):
        f = freq * 2 ** (detune / 12)
        phase = rng.uniform(0, 2 * np.pi)
        for k in range(1, 7):                       # soft saw: few harmonics, steep roll-off
            out += np.sin(2 * np.pi * f * k * t + phase * k) / k ** 1.7
    return out


MOODS = {   # progression choices, root register shift, ping density, brightness (harmonics)
    "wonder": ([0, 2], 1.0, 2.2, 6),
    "dark": ([0, 1], 0.84, 4.0, 4),
    "tense": ([1], 0.94, 3.0, 5),
    "uplifting": ([2, 0], 1.12, 1.6, 7),
}


def _kick(bpm, total, rng):
    out = np.zeros(total)
    n = int(SR * 0.45)
    t = np.arange(n) / SR
    hit = np.sin(2 * np.pi * np.cumsum(45 + 70 * np.exp(-t * 30)) / SR) * np.exp(-t * 9)
    step = int(SR * 60 / bpm)
    for at in range(int(SR * 3.0), total - n, step):   # beat enters after the hook
        out[at:at + n] += hit
    return out


def ambient_score(path, seconds, seed=None, mood="wonder", bpm=80, pulse=False):
    rng = np.random.default_rng(seed if seed is not None else random.randrange(1 << 30))
    progs, shift, ping_gap, _bright = MOODS.get(str(mood).lower(), MOODS["wonder"])
    root = float(rng.choice(ROOTS)) * shift
    prog = PROGRESSIONS[int(rng.choice(progs))]
    bpm = float(min(130, max(55, bpm or 80)))
    chord_len = 60 / bpm * 8                      # two bars of 4/4 per chord
    total = int(SR * (seconds + 1.0))
    t_all = np.arange(total) / SR
    pad = np.zeros(total)
    fade = int(SR * 1.5)
    start, i = 0, 0
    while start < total:
        n = min(int(SR * chord_len) + fade, total - start)
        t = np.arange(n) / SR
        chord = prog[i % len(prog)]
        seg = sum(_pad_note(root * 2 * 2 ** (s / 12), t, rng) for s in chord) / len(chord)
        env = np.minimum(1, np.minimum(t / 1.5, (n / SR - t) / 1.5).clip(0) + 0.0)
        pad[start:start + n] += seg * env
        start += int(SR * chord_len)
        i += 1
    pad *= 0.75 + 0.25 * np.sin(2 * np.pi * 0.07 * t_all + rng.uniform(0, 6))   # slow breathing
    sub = 0.35 * np.sin(2 * np.pi * root * t_all) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.05 * t_all))
    # sparse high "star" pings from the scale, two octaves up
    pings = np.zeros(total)
    scale = [0, 3, 7, 10, 12, 15, 19]
    for _ in range(int(seconds / ping_gap)):
        at = int(rng.uniform(1.0, seconds) * SR)
        f = root * 8 * 2 ** (int(rng.choice(scale)) / 12)
        n = min(int(SR * 2.5), total - at)
        tt = np.arange(n) / SR
        pings[at:at + n] += 0.18 * np.sin(2 * np.pi * f * tt) * np.exp(-tt * 2.2)
    mix = pad + sub + pings
    mix = _reverb(mix, 3.0, 0.5, int(rng.integers(1 << 30)))
    if pulse:
        k = _kick(bpm, total, rng)
        mix = mix / (np.max(np.abs(mix)) + 1e-9) + 0.55 * k
    mix *= np.minimum(1, t_all / 2.0)                                   # fade in
    mix /= np.max(np.abs(mix)) + 1e-9
    # gentle stereo width with a tiny delay on one side
    d = int(SR * 0.011)
    left, right = mix, np.concatenate([np.zeros(d), mix[:-d]])
    _write(path, np.stack([left, right], axis=1) * 0.5)
    return path


def _whoosh(rng, length=0.55):
    n = int(SR * length)
    noise = rng.standard_normal(n)
    t = np.linspace(0, 1, n)
    cutoff = 0.02 + 0.35 * np.sin(np.pi * t) ** 2         # filter opens then closes
    y, acc = np.zeros(n), 0.0
    for i in range(n):                                     # one-pole low-pass with moving cutoff
        acc += cutoff[i] * (noise[i] - acc)
        y[i] = acc
    y *= np.sin(np.pi * t) ** 2
    return y / (np.max(np.abs(y)) + 1e-9)


def _impact(rng, length=2.2):
    n = int(SR * length)
    t = np.arange(n) / SR
    freq = 38 + 60 * np.exp(-t * 9)
    body = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 2.4)
    click = rng.standard_normal(n) * np.exp(-t * 60) * 0.35
    y = _reverb(body + click, 2.0, 0.35, int(rng.integers(1 << 30)))
    return y / (np.max(np.abs(y)) + 1e-9)


def sfx_track(path, seconds, cuts, seed=None):
    """Low impact at 0s, whooshes that peak on each cut time in `cuts`."""
    rng = np.random.default_rng(seed if seed is not None else random.randrange(1 << 30))
    total = int(SR * (seconds + 1.0))
    out = np.zeros(total)
    imp = _impact(rng)
    out[: len(imp)] += 0.9 * imp[: total]
    for c in cuts:
        w = _whoosh(rng, float(rng.uniform(0.4, 0.6)))
        at = int((c - len(w) / SR * 0.55) * SR)
        if at < 0 or at + len(w) > total:
            continue
        out[at:at + len(w)] += 0.35 * w
    out = np.clip(out, -1, 1)
    _write(path, np.stack([out, out], axis=1) * 0.8)
    return path
