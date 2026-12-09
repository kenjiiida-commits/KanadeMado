"""鼻歌 → 音符 → 指示ファイル（.kanade）

1. 音声を16kHzモノラルに読み込む（ffmpegで何の形式でもOK）
2. YIN法で 10ミリ秒ごとの音の高さを調べる
3. 高さの変わり目と、声の切れ目で音を区切る
4. 全体の音程のずれを直し、調を推定して音階に合わせる
5. テンポを推定して、拍に合わせる
6. 小節ごとに合うコードを付ける
"""
import math
import subprocess

import numpy as np

from . import kanade

SR = 16000
HOP = 160          # 10ms
FRAME = 1024       # 64ms（低い声まで拾える）
FMIN, FMAX = 70.0, 1000.0

MAJOR_PROFILE = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR_PROFILE = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]


class HumError(Exception):
    pass


# ------------------------------------------------------------ 読み込み
def load_audio(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
                        "-f", "s16le", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise HumError("音声ファイルを読めませんでした：" + r.stderr.decode(errors="ignore")[-300:])
    x = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if len(x) < SR // 2:
        raise HumError("録音が短すぎます（0.5秒以上歌ってください）")
    return x


# ------------------------------------------------------------ 高さ検出（YIN）
def pitch_track(x):
    """10msごとの (周波数Hz または 0, はっきり度0〜1, 音量) を返す"""
    x = x - np.mean(x)
    peak = np.max(np.abs(x)) or 1.0
    x = x / peak
    n = 1 + max(0, (len(x) - FRAME) // HOP)
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))

    tau_min = int(SR / FMAX)
    tau_max = min(int(SR / FMIN), FRAME // 2)
    W = FRAME // 2
    # 差分関数 d(tau) = Σ(x_j - x_{j+tau})^2 をFFTでまとめて計算
    f = np.fft.rfft(frames, n=2 * FRAME, axis=1)
    fw = np.fft.rfft(frames[:, :W], n=2 * FRAME, axis=1)
    # r(tau) = Σ_{j<W} x_j x_{j+tau}
    acf_w = np.fft.irfft(f * np.conj(fw), axis=1)[:, :tau_max + 1]
    sq = frames ** 2
    cs = np.concatenate([np.zeros((n, 1)), np.cumsum(sq, axis=1)], axis=1)
    taus = np.arange(tau_max + 1)
    e0 = cs[:, W][:, None]                                   # Σ_{j<W} x_j^2
    et = cs[:, W + taus] - cs[:, taus]                       # Σ_{j<W} x_{j+tau}^2
    d = e0 + et - 2 * acf_w
    d[:, 0] = 0
    cum = np.cumsum(d[:, 1:], axis=1) / np.arange(1, tau_max + 1)
    cmnd = np.ones_like(d)
    cmnd[:, 1:] = d[:, 1:] / np.maximum(cum, 1e-12)

    freqs = np.zeros(n)
    conf = np.zeros(n)
    thresh = 0.15
    for i in range(n):
        row = cmnd[i]
        cand = np.where(row[tau_min:tau_max] < thresh)[0]
        if len(cand):
            t = cand[0] + tau_min
            while t + 1 < tau_max and row[t + 1] < row[t]:
                t += 1
        else:
            t = int(np.argmin(row[tau_min:tau_max])) + tau_min
        c = 1.0 - row[t]
        if 1 <= t < tau_max - 1:  # 放物線補間でなめらかに
            a, b, cc = row[t - 1], row[t], row[t + 1]
            den = a - 2 * b + cc
            shift = 0.5 * (a - cc) / den if den else 0
        else:
            shift = 0
        freqs[i] = SR / (t + shift) if t + shift > 0 else 0
        conf[i] = c
    return freqs, conf, rms


# ------------------------------------------------------------ 音に区切る
def fine_envelope(x, n):
    """20ms窓・10msごとの音量（声の短い切れ目を見つける用）"""
    w = 320
    x = np.concatenate([x, np.zeros(FRAME)])
    idx = np.arange(w)[None, :] + HOP * np.arange(n)[:, None] + (FRAME - w) // 2
    return np.sqrt(np.mean(x[idx] ** 2, axis=1))


def segment(freqs, conf, rms, min_len=0.09):
    """[(始まり秒, 長さ秒, 高さ(MIDI小数))] を返す"""
    level = np.percentile(rms, 90) if len(rms) else 0
    voiced = (conf > 0.75) & (rms > max(0.02, level * 0.12)) & (freqs > FMIN) & (freqs < FMAX)
    midi = np.where(voiced, 69 + 12 * np.log2(np.maximum(freqs, 1) / 440.0), np.nan)
    # 1オクターブとびの誤検出をならす
    for i in range(1, len(midi) - 1):
        if not np.isnan(midi[i]) and not np.isnan(midi[i - 1]) and not np.isnan(midi[i + 1]):
            if abs(midi[i] - midi[i - 1]) > 9 and abs(midi[i] - midi[i + 1]) > 9:
                midi[i] = (midi[i - 1] + midi[i + 1]) / 2
    # 中央値フィルタ（5フレーム）
    sm = midi.copy()
    for i in range(len(midi)):
        w = midi[max(0, i - 2):i + 3]
        w = w[~np.isnan(w)]
        sm[i] = np.median(w) if len(w) >= 3 and not np.isnan(midi[i]) else midi[i]

    env = rms

    notes = []
    cur = []
    start = None
    min_frames = int(min_len * SR / HOP)

    def close(end):
        if start is not None and end - start >= min_frames:
            seg = np.array(cur)
            notes.append((start * HOP / SR, (end - start) * HOP / SR, float(np.median(seg))))

    i = 0
    while i < len(sm):
        v = sm[i]
        if np.isnan(v):
            close(i)
            cur, start = [], None
            i += 1
            continue
        if start is None:
            start, cur = i, [v]
            i += 1
            continue
        ref = np.median(cur[-15:])
        jump = abs(v - ref) > 0.75
        if jump:
            # 3フレーム以上続いたら本当の音の変わり目
            ahead = sm[i:i + 3]
            if len(ahead) == 3 and not np.any(np.isnan(ahead)) and np.all(np.abs(ahead - ref) > 0.75):
                close(i)
                start, cur = i, [v]
                i += 1
                continue
        # 音量がいったん下がってまた上がったら、同じ高さでも別の音
        if len(cur) > min_frames and i + 3 < len(env):
            peak_before = max(env[start:i])
            local_min = (env[i] < 0.45 * peak_before and env[i] <= env[i - 1]
                         and max(env[i + 1:i + 4]) > env[i] * 1.6)
            if local_min:
                close(i)
                start, cur = i, [v]
                i += 1
                continue
        cur.append(v)
        i += 1
    close(len(sm))
    return notes


# ------------------------------------------------------------ 音程・調
def tuning_offset(notes):
    """全体の音程のずれ（半音の何分の一か）を長さの重みつきで求める"""
    if not notes:
        return 0.0
    ang = np.array([2 * math.pi * (p - round(p)) for _, _, p in notes])
    w = np.array([d for _, d, _ in notes])
    a = math.atan2(np.sum(w * np.sin(ang)), np.sum(w * np.cos(ang)))
    return a / (2 * math.pi)


def detect_key(pitches, durs):
    hist = np.zeros(12)
    for p, d in zip(pitches, durs):
        hist[int(round(p)) % 12] += d
    best = (-9, 0, "major")
    for root in range(12):
        for mode, prof in (("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)):
            r = np.corrcoef(hist, np.roll(prof, root))[0, 1]
            if not np.isnan(r) and r > best[0]:
                best = (r, root, mode)
    return best[1], best[2]


def snap_to_scale(p, root, mode):
    scale = MAJOR if mode == "major" else MINOR + [11]  # 短調は導音（和声的短音階）も
    allowed = [root + s + 12 * o for o in range(-1, 11) for s in scale]
    return min(allowed, key=lambda a: abs(a - p))


# ------------------------------------------------------------ テンポ・拍
def estimate_tempo(onsets):
    """音の始まりが8分音符の格子にいちばん合うテンポを探す"""
    if len(onsets) < 3:
        return 90.0, onsets[0] if onsets else 0.0
    best = (9.0, 90.0, onsets[0])
    for bpm in np.arange(56, 161, 1.0):
        grid = 30.0 / bpm  # 8分音符の秒数
        for ph in np.linspace(0, grid, 8, endpoint=False):
            pos = (np.array(onsets) - onsets[0] + ph) / grid
            err = np.mean(np.abs(pos - np.round(pos)))
            # 速すぎ・遅すぎは少し不利に（90前後を好む）
            score = err + 0.04 * abs(math.log2(bpm / 92.0))
            if score < best[0]:
                best = (score, bpm, onsets[0] - ph)
    return best[1], best[2]


# ------------------------------------------------------------ コード付け
def harmonize(bars_notes, root, mode):
    """小節ごとの [(拍位置, 長さ, 高さ)] から、合う3和音の名前を選ぶ"""
    scale = MAJOR if mode == "major" else MINOR
    degrees = [0, 3, 4, 5, 1, 2] if mode == "major" else [0, 3, 4, 5, 2, 6]
    chords = []
    for bi, notes in enumerate(bars_notes):
        best = (-1e9, 0)
        for deg in degrees:
            tones = {(root + scale[(deg + k * 2) % 7]) % 12 for k in range(3)}
            sc = 0.0
            if mode == "minor" and deg == 4:
                tones = tones | {(root + 11) % 12}
            for pos, ln, p in notes:
                w = ln * (1.6 if abs(pos % 2) < 1e-6 else 1.0)
                sc += w if int(p) % 12 in tones else -0.6 * w
            if deg == 0:
                sc += 0.6 + (1.5 if bi in (0, len(bars_notes) - 1) else 0)
            elif deg in (3, 4):
                sc += 0.3
            if chords and chords[-1][1] == deg:
                sc -= 0.4  # 同じコードが続きすぎないように
            if sc > best[0]:
                best = (sc, deg)
        deg = best[1]
        pitches = [60 + root + scale[(deg + k * 2) % 7] + (12 if (deg + k * 2) >= 7 else 0)
                   for k in range(3)]
        if mode == "minor" and deg == 4:
            pitches[1] += 1  # 短調のVは長三和音（導音を使う）
        chords.append((kanade.chord_name(pitches), deg))
    if mode == "major" and len(chords) >= 2 and chords[-2][1] not in (3, 4):
        # 最後の手前はV（終わった感じを出す）
        v = [60 + root + scale[(4 + k * 2) % 7] + (12 if (4 + k * 2) >= 7 else 0) for k in range(3)]
        chords[-2] = (kanade.chord_name(v), 4)
    return [c for c, _ in chords]


# ------------------------------------------------------------ まとめ
def transcribe(path, grid="eighth", tempo=None, octave="auto", snap=True):
    """鼻歌ファイルを .kanade 用の dict にし、(doc, 説明) を返す"""
    x = load_audio(path)
    freqs, conf, rms = pitch_track(x)
    notes = segment(freqs, conf, fine_envelope(x / (np.max(np.abs(x)) or 1), len(rms)))
    if len(notes) < 2:
        raise HumError("音がほとんど聞き取れませんでした。マイクに近づいて、"
                       "「ルールー」や「ラーラー」で、はっきり歌ってみてください。")

    off = tuning_offset(notes)
    pitches = [p - off for _, _, p in notes]
    durs = [d for _, d, _ in notes]
    root, mode = detect_key(pitches, durs)
    if snap:
        pitches = [snap_to_scale(p, root, mode) for p in pitches]
    else:
        pitches = [int(round(p)) for p in pitches]

    # 高さ：聴きやすい高さ（真ん中あたりが A4〜E5）に移す
    med = float(np.median(pitches))
    if octave == "auto":
        shift = 12 * round((69 - med) / 12)
    else:
        shift = {"same": 0, "up": 12, "down": -12}[octave]
    pitches = [p + shift for p in pitches]

    onsets = [s for s, _, _ in notes]
    if tempo:
        bpm = float(tempo)
        t0 = onsets[0]
    else:
        bpm, t0 = estimate_tempo(onsets)
    beat = 60.0 / bpm
    step = 0.5 if grid == "eighth" else 0.25

    # 拍に合わせる（始まりを格子へ、長さは次の音まで or 歌った長さ）
    q = []
    for (s, d, _), p in zip(notes, pitches):
        qs = round((s - t0) / beat / step) * step
        qe = round((s + d - t0) / beat / step) * step
        q.append([max(0.0, qs), max(qs + step, qe), int(p)])
    q.sort()
    merged = []
    for n in q:
        if merged and abs(merged[-1][0] - n[0]) < 1e-6:
            continue  # 同じ位置に2つ来たら最初を残す
        merged.append(n)
    for a, b in zip(merged, merged[1:]):
        a[1] = min(a[1], b[0])
        # 小さなすき間（8分以下）は前の音をのばしてつなぐ
        if b[0] - a[1] <= step + 1e-6:
            a[1] = b[0]
    first = merged[0][0]
    # 最初に歌った音を1小節目の1拍目にそろえる
    lead = first
    for n in merged:
        n[0] -= lead
        n[1] -= lead
    total = math.ceil((merged[-1][1]) / 4 - 1e-6) * 4
    total = max(total, 4)
    merged[-1][1] = max(merged[-1][1], min(total, merged[-1][0] + 2))

    # メロディ文字列（小節ごとに | で区切る。小節をまたぐ音は分けて書く）
    tokens_by_bar = [[] for _ in range(total // 4)]
    bars_notes = [[] for _ in range(total // 4)]
    pos = 0.0
    events = []
    for s, e, p in merged:
        if s > pos + 1e-6:
            events.append((pos, s - pos, None))
        events.append((s, e - s, p))
        pos = e
    if pos < total - 1e-6:
        events.append((pos, total - pos, None))
    for s, ln, p in events:
        while ln > 1e-6:
            bar = int(s // 4 + 1e-9)
            room = (bar + 1) * 4 - s
            part = min(ln, room)
            name = "R" if p is None else kanade.pitch_name(p)
            tokens_by_bar[bar].append(f"{name}:{kanade.fmt_beats(part)}")
            if p is not None:
                bars_notes[bar].append((s - bar * 4, part, p))
            s += part
            ln -= part
    melody = " | ".join(" ".join(t) for t in tokens_by_bar)
    chords = harmonize(bars_notes, root, mode)

    key_name = kanade.PC_NAMES[root] + ("m" if mode == "minor" else "")
    doc = {
        "format": kanade.FORMAT_NAME, "version": kanade.FORMAT_VERSION,
        "title": "鼻歌の曲",
        "tempo": int(round(bpm)),
        "key": key_name, "scale": mode,
        "instruments": {"melody": "piano", "chords": "warm_pad",
                        "bass": "finger_bass", "drums": "none"},
        "chord_style": "pad",
        "sections": {"hum": {"chords": chords, "melody": melody}},
        "structure": ["hum"],
        "made_by": "かなで窓 鼻歌から作成",
    }
    kanade.validate(doc)
    info = {
        "notes": len(merged), "bars": total // 4, "key": key_name, "mode": mode,
        "tempo": int(round(bpm)), "tuning_cents": int(round(off * 100)),
        "octave_shift": shift // 12, "seconds": len(x) / SR,
    }
    return doc, info
