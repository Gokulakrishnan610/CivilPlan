#!/usr/bin/env python3
# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Writes public/music.wav: an original, calm lo-fi loop for the Rova videos (no samples, no licence needed).

Cmaj7 – Am7 – Fmaj7 – G6 at 88 BPM: a soft pad, a round bass, gentle drums from bar 3 and a quiet
plucked arpeggio. python3 scripts/make-music.py [seconds]
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 112
BEAT = 60 / BPM
BAR = 4 * BEAT
SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 185
N = int(SR * SECONDS)
rng = np.random.default_rng(7)
out = np.zeros((N, 2))


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def add(signal, start, pan=0.0, gain=1.0):
    i = int(start * SR)
    if i >= N:
        return
    s = signal[: N - i] * gain
    out[i : i + len(s), 0] += s * (1 - max(pan, 0))
    out[i : i + len(s), 1] += s * (1 + min(pan, 0))


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for k in range(len(x)):
        acc = (1 - a) * x[k] + a * acc
        y[k] = acc
    return y


def envelope(length, attack, release):
    n = int(length * SR)
    env = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    env[:a] = np.linspace(0, 1, a)
    env[-r:] *= np.linspace(1, 0, r)
    return env


def pad_note(midi, length):
    t = np.arange(int(length * SR)) / SR
    tone = sum(np.sin(2 * np.pi * hz(midi) * d * h * t + rng.random() * 6) / h ** 1.6
               for d in (0.997, 1.0, 1.003) for h in (1, 2, 3))
    return tone * envelope(length, 0.8, 1.2) / 9


def pluck(midi, length=0.9):
    t = np.arange(int(length * SR)) / SR
    tone = np.sin(2 * np.pi * hz(midi) * t) + 0.3 * np.sin(4 * np.pi * hz(midi) * t)
    return tone * np.exp(-t * 5.5) * envelope(length, 0.004, 0.05)


def bass(midi, length):
    t = np.arange(int(length * SR)) / SR
    tone = np.sin(2 * np.pi * hz(midi) * t) + 0.25 * np.sin(4 * np.pi * hz(midi) * t)
    return tone * np.exp(-t * 1.6) * envelope(length, 0.01, 0.12)


def kick():
    t = np.arange(int(0.35 * SR)) / SR
    freq = 50 + 70 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 9)


def noise_hit(length, decay, cutoff):
    t = np.arange(int(length * SR)) / SR
    n = rng.standard_normal(len(t))
    hp = n - lowpass(n, cutoff)  # keep the bright part
    return hp * np.exp(-t * decay)


CHORDS = [  # (bass root, pad notes, arpeggio notes)
    (36, [60, 64, 67, 71], [72, 76, 79, 83, 79, 76]),   # Cmaj7
    (33, [57, 60, 64, 67], [69, 72, 76, 79, 76, 72]),   # Am7
    (29, [57, 60, 64, 65], [65, 69, 72, 76, 72, 69]),   # Fmaj7
    (31, [59, 62, 64, 67], [67, 71, 74, 76, 74, 71]),   # G6
]

KICK, HAT, CLAP = kick(), noise_hit(0.08, 60, 6000), noise_hit(0.25, 18, 1500)
bars = int(SECONDS / BAR) + 1
for b in range(bars):
    start = b * BAR
    root, pad, arp = CHORDS[b % 4]
    for note in pad:
        add(pad_note(note, BAR + 1.0), start, pan=rng.uniform(-0.4, 0.4), gain=0.55)
    if b >= 1:
        add(bass(root, BEAT * 2), start, gain=0.55)
        add(bass(root, BEAT * 2), start + 2 * BEAT, gain=0.45)
    if b >= 2:
        for beat in range(4):
            if beat in (0, 2):
                add(KICK, start + beat * BEAT, gain=0.55)
            if beat in (1, 3):
                add(CLAP, start + beat * BEAT, gain=0.07)
            for half in (0.5,):
                add(HAT, start + (beat + half) * BEAT, pan=0.3, gain=0.05)
    if b >= 4:
        steps = [i for i in range(8) if rng.random() < 0.7]
        for i in steps:
            add(pluck(arp[i % len(arp)]), start + i * BEAT / 2, pan=rng.uniform(-0.5, 0.5), gain=0.13)

# Soften everything, add a little echo and fade in and out.
for ch in range(2):
    out[:, ch] = lowpass(out[:, ch], 5200)
delay = int(BEAT * 0.75 * SR)
out[delay:] += 0.22 * out[:-delay][:, ::-1]
fade_in, fade_out = int(1.5 * SR), int(4 * SR)
out[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
out[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
out /= np.max(np.abs(out)) / 0.7

target = Path(__file__).resolve().parent.parent / "public" / "music-reel.wav"
with wave.open(str(target), "wb") as f:
    f.setnchannels(2)
    f.setsampwidth(2)
    f.setframerate(SR)
    f.writeframes((out * 32767).astype(np.int16).tobytes())
print(f"wrote {target} ({SECONDS:.0f} s)")
