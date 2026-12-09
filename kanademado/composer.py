"""かなで窓 自動作曲：雰囲気プリセットから指示ファイル（.kanade）を作る"""
import random

from . import kanade

MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]
DORIAN = [0, 2, 3, 5, 7, 9, 10]

PRESETS = {
    "bright": {
        "label": "明るい", "desc": "元気でポップ。紹介動画のオープニングに",
        "root": 60, "scale": MAJOR, "mode": "major", "prog": [0, 4, 5, 3], "tempo": 120,
        "melody": "piano", "chords": "epiano", "bass": "finger_bass", "drums": "pop",
        "chord_style": "pulse", "density": 0.7, "seventh": False,
    },
    "calm": {
        "label": "しっとり", "desc": "ゆったり落ち着いた曲。思い出話や締めくくりに",
        "root": 57, "scale": MINOR, "mode": "minor", "prog": [0, 5, 2, 6], "tempo": 76,
        "melody": "piano", "chords": "strings", "bass": "acoustic_bass", "drums": "none",
        "chord_style": "pad", "density": 0.45, "seventh": True,
    },
    "explain": {
        "label": "解説動画向け", "desc": "声のじゃまをしない軽い曲。ずんだもん解説に",
        "root": 62, "scale": MAJOR, "mode": "major", "prog": [0, 5, 3, 4], "tempo": 100,
        "melody": "marimba", "chords": "epiano", "bass": "finger_bass", "drums": "soft",
        "chord_style": "arp", "density": 0.4, "seventh": True,
    },
    "exciting": {
        "label": "わくわく", "desc": "テンポ速めで勢いのある曲。新機能の紹介に",
        "root": 64, "scale": MAJOR, "mode": "major", "prog": [5, 3, 0, 4], "tempo": 140,
        "melody": "saw", "chords": "distortion_guitar", "bass": "synth_bass", "drums": "fast",
        "chord_style": "pulse", "density": 0.75, "seventh": False,
    },
    "mystery": {
        "label": "ふしぎ", "desc": "宇宙や謎めいた雰囲気。そらみ窓の動画に",
        "root": 62, "scale": DORIAN, "mode": "minor", "prog": [0, 3, 0, 6], "tempo": 84,
        "melody": "music_box", "chords": "warm_pad", "bass": "synth_bass", "drums": "soft",
        "chord_style": "pad", "density": 0.4, "seventh": True,
    },
    "retro": {
        "label": "レトロゲーム", "desc": "昔のゲーム機のピコピコ音。昔話やゲームの話に",
        "root": 60, "scale": MAJOR, "mode": "major", "prog": [0, 3, 4, 0], "tempo": 132,
        "melody": "square", "chords": "square", "bass": "synth_bass", "drums": "chip",
        "chord_style": "arp", "density": 0.8, "seventh": False,
    },
}

BEAT = 1.0


def chord_tones(root, scale, degree, seventh):
    out = []
    for i in range(4 if seventh else 3):
        idx = degree + i * 2
        octave, step = divmod(idx, 7)
        out.append(root + scale[step] + 12 * octave)
    return out


def scale_pitches(root, scale, low, high):
    return sorted(root + s + 12 * o for o in range(-2, 4) for s in scale
                  if low <= root + s + 12 * o <= high)


def _rhythm(rnd, density):
    """1小節ぶんのリズム [(位置, 長さ)]（拍単位）"""
    notes, pos = [], 0.0
    choices = [0.5, 1, 1, 2] if density > 0.5 else [1, 1, 2, 2]
    while pos < 4 - 1e-6:
        ln = min(rnd.choice(choices), 4 - pos)
        notes.append((pos, ln, rnd.random() < density or pos == 0))
        pos += ln
    return notes


def _melody_section(rnd, p, root, scale, bars, density):
    """コード（度数のリスト）に合うメロディを作り、文字列で返す"""
    rng = scale_pitches(root, scale, root + 5, root + 24)
    prev = rng[len(rng) // 2]
    motif = [_rhythm(rnd, density), _rhythm(rnd, density)]
    tokens = []
    for i, deg in enumerate(bars):
        chord = chord_tones(root, scale, deg, p["seventh"])
        pcs = {c % 12 for c in chord}
        rhythm = list(motif[i % 2])
        if i == len(bars) - 1:  # 部分の最後は長くのばす
            rhythm = [(0, 2, True), (2, 2, True)]
        bar_tok = []
        for pos, ln, play in rhythm:
            if not play:
                bar_tok.append(f"R:{kanade.fmt_beats(ln)}")
                continue
            strong = abs(pos % 2) < 1e-6
            cands = [x for x in rng if x % 12 in pcs] if strong else rng
            near = sorted(cands, key=lambda x: abs(x - prev))[:4]
            nxt = rnd.choice(near[:3] if strong else near)
            if nxt == prev and len(near) > 1 and rnd.random() < 0.6:
                nxt = near[1]
            prev = nxt
            bar_tok.append(f"{kanade.pitch_name(nxt)}:{kanade.fmt_beats(ln)}")
        tokens.append(" ".join(_merge_rests(bar_tok)))
    return " | ".join(tokens)


def _merge_rests(toks):
    out = []
    for t in toks:
        if t.startswith("R:") and out and out[-1].startswith("R:"):
            total = float(out[-1][2:]) + float(t[2:])
            out[-1] = f"R:{kanade.fmt_beats(total)}"
        else:
            out.append(t)
    return out


def make_doc(preset_key, seed=0, tempo=None):
    """雰囲気から指示ファイル（dict）を作る"""
    p = PRESETS[preset_key]
    rnd = random.Random(seed)
    root = p["root"] + rnd.choice([0, 0, 2, -2, 5, -3])
    scale = p["scale"]
    prog = list(p["prog"])
    alt = list(prog)
    if rnd.random() < 0.5:
        alt[2] = rnd.choice([1, 3, 5])
    else:
        alt = alt[1::-1] + alt[2:]

    def names(degs):
        return [kanade.chord_name(chord_tones(root, scale, d, p["seventh"])) for d in degs]

    a_bars = prog + prog
    b_bars = alt + alt
    doc = {
        "format": kanade.FORMAT_NAME, "version": kanade.FORMAT_VERSION,
        "title": f"{p['label']}（曲番号 {seed}）",
        "tempo": tempo or p["tempo"],
        "key": kanade.PC_NAMES[root % 12] + ("m" if p["mode"] == "minor" else ""),
        "scale": p["mode"],
        "instruments": {"melody": p["melody"], "chords": p["chords"],
                        "bass": p["bass"], "drums": p["drums"]},
        "chord_style": p["chord_style"],
        "sections": {
            "intro": {"chords": names(prog[:2])},
            "A": {"chords": names(a_bars),
                  "melody": _melody_section(rnd, p, root, scale, a_bars, p["density"])},
            "B": {"chords": names(b_bars),
                  "melody": _melody_section(rnd, p, root, scale, b_bars, p["density"] + 0.1)},
        },
        "structure": ["intro", "A", "B"],
        "made_by": f"かなで窓 自動作曲（{preset_key}, seed {seed}）",
    }
    return doc
