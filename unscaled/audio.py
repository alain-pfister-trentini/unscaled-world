"""Narration (Kokoro, Apache-2.0, runs locally), plus fully synthesised music and SFX: no licences needed."""
import hashlib
import urllib.request
import wave
from functools import lru_cache

import numpy as np

from .config import CFG, MODELS

SR = 24000
MODEL_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILES = {
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}


def ensure_models():
    MODELS.mkdir(parents=True, exist_ok=True)
    for name, sha in MODEL_FILES.items():
        p = MODELS / name
        if not p.exists():
            tmp = p.with_suffix(".part")
            urllib.request.urlretrieve(MODEL_BASE + name, tmp)
            tmp.rename(p)
        with open(p, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                p.unlink()
                raise RuntimeError(f"checksum mismatch for {name}")


@lru_cache(1)
def _kokoro():
    from kokoro_onnx import Kokoro
    ensure_models()
    return Kokoro(str(MODELS / "kokoro-v1.0.int8.onnx"), str(MODELS / "voices-v1.0.bin"))


@lru_cache(None)
def speak(text):
    if not text:
        return np.zeros(0)
    v = CFG["voice"]
    a, sr = _kokoro().create(text, voice=v["name"], speed=v["speed"], lang="en-us")
    assert sr == SR
    a = np.asarray(a, float).ravel()
    loud = np.flatnonzero(np.abs(a) > 0.01)
    if not len(loud):
        raise RuntimeError(f"TTS returned silence for: {text!r}")
    return a[max(loud[0] - 240, 0):loud[-1] + 1200]


def _env(n, attack, decay):
    t = np.arange(n) / SR
    return np.minimum(t / attack, 1) * np.exp(-t / decay)


def _tone(f, dur, attack, decay, partials=(1, .35, .12)):
    n = int(dur * SR)
    t = np.arange(n) / SR
    return sum(a * np.sin(2 * np.pi * f * (i + 1) * t) for i, a in enumerate(partials)) * _env(n, attack, decay)


def sfx(kind):
    rng = np.random.default_rng(1)
    if kind == "tick":
        return .35 * _tone(1500, .06, .001, .012)
    if kind == "pop":
        n = int(.14 * SR)
        f = np.linspace(380, 820, n)
        return .5 * np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .002, .04)
    if kind == "ding":
        return .4 * (_tone(988, .7, .002, .18) + _tone(1319, .7, .002, .22))
    if kind == "boom":
        n = int(.9 * SR)
        f = 95 * np.exp(-np.arange(n) / SR * 4) + 38
        return .9 * np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .003, .25)
    if kind == "whoosh":
        n = int(.55 * SR)
        x = rng.normal(size=n)
        x = np.convolve(x, np.ones(9) / 9, "same") - np.convolve(x, np.ones(60) / 60, "same")
        return .5 * x * np.sin(np.pi * np.arange(n) / n) ** 2
    raise ValueError(kind)


PROGRESSIONS = [(57, 53, 48, 55), (50, 58, 53, 48), (52, 48, 55, 50), (57, 52, 53, 55)]


def music(dur, seed):
    rng = np.random.default_rng(seed)
    beat = 60 / rng.integers(96, 116)
    prog = PROGRESSIONS[rng.integers(len(PROGRESSIONS))]
    minor = {57, 50, 52}
    pattern = rng.permutation([0, 1, 2, 3, 2, 1, 3, 0])
    n = int(dur * SR)
    out = np.zeros(n + SR * 6)

    def add(t, sig, g):
        i = int(t * SR)
        if i < n:
            out[i:i + len(sig)] += g * sig
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    kick = sfx("boom")[:int(.3 * SR)]
    t, bar = 0.0, 0
    while t < dur:
        root = prog[bar % 4]
        chord = [root, root + (3 if root in minor else 4), root + 7, root + 12]
        for m in chord:
            add(t, _tone(hz(m), beat * 4.4, .25, 2.2, (1, .2)), .07)
        add(t, _tone(hz(root - 12), beat * 2, .01, .5), .16)
        for i in range(8):
            add(t + i * beat / 2, _tone(hz(chord[pattern[i]] + 12), .5, .004, .16), .08)
        if bar > 0:
            for i in range(4):
                add(t + i * beat, kick, .22)
        t, bar = t + 4 * beat, bar + 1
    out = out[:n]
    fade = int(.6 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


def mix(voice, effects, dur, seed):
    """voice/effects: [(start seconds, samples)]. Music ducks under the voice."""
    n = int(dur * SR)
    v, fx = np.zeros(n), np.zeros(n)
    for bus, items in ((v, voice), (fx, effects)):
        for t, s in items:
            i = int(t * SR)
            s = s[:max(n - i, 0)]
            bus[i:i + len(s)] += s
    win = int(.2 * SR)
    active = np.convolve((np.abs(v) > .02).astype(float), np.ones(win) / win, "same")
    duck = 1 - .6 * np.clip(active * 3, 0, 1)
    out = v / max(np.abs(v).max(), 1e-6) * .8 + fx * .35 + music(dur, seed) * .75 * duck
    return out / max(np.abs(out).max(), 1e-6) * .9


def write_wav(path, a):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())
