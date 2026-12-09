"""テスト用の「人の鼻歌っぽい」音を作る：音程のずれ・ビブラート・タイミングのゆれ・息の雑音入り"""
import sys, numpy as np, subprocess
SR = 16000
def hum(notes, bpm, detune_cents=-30, jitter=0.04, seed=1, octave=0, path="/tmp/hum.wav", gap=0.06):
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    out = np.zeros(int(SR * (sum(b for _, b in notes) * beat + 1.5)))
    t = 0.3
    for name, beats in notes:
        dur = beats * beat
        if name != "R":
            midi = name + 12 * octave + detune_cents / 100 + rng.normal(0, 0.12)
            st = t + rng.normal(0, jitter)
            n = int((dur - gap) * SR)
            tt = np.arange(n) / SR
            f0 = 440 * 2 ** ((midi - 69) / 12)
            # 歌い始めは少し下からすくい上げる＋ビブラート
            bend = -0.6 * np.exp(-tt / 0.04)
            vib = 0.25 * np.sin(2 * np.pi * 5.5 * tt) * np.clip(tt / 0.3, 0, 1)
            f = f0 * 2 ** ((bend + vib) / 12)
            ph = 2 * np.pi * np.cumsum(f) / SR
            sig = sum((0.8 ** k) * np.sin((k + 1) * ph) for k in range(6))
            env = np.minimum(1, tt / 0.03) * np.minimum(1, (n / SR - tt) / 0.05)
            i0 = int(st * SR)
            out[i0:i0 + n] += 0.25 * sig * env
        t += dur
    out += rng.normal(0, 0.004, len(out))
    data = (np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "-", path], input=data, check=True)
    return path
