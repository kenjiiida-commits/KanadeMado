"""かなで窓の指示ファイル（.kanade）を読み書きし、MIDIにする

.kanade はJSON形式。人間にもClaudeにも書きやすいように、
コードは "C" "Am7" "F/A"、メロディは "E4:1 D4:0.5 R:0.5" のように書く。
"""
import json
import math
import random
import re
import struct

PPQ = 480
BEAT = PPQ
BAR = PPQ * 4

FORMAT_NAME = "kanade"
FORMAT_VERSION = 1

# 楽器名 → GM音色番号（0始まり）
INSTRUMENTS = {
    "piano": 0, "bright_piano": 1, "epiano": 4, "harpsichord": 6, "celesta": 8,
    "glockenspiel": 9, "music_box": 10, "vibraphone": 11, "marimba": 12, "xylophone": 13,
    "organ": 16, "accordion": 21, "harmonica": 22,
    "nylon_guitar": 24, "steel_guitar": 25, "clean_guitar": 27, "overdrive_guitar": 29,
    "distortion_guitar": 30,
    "acoustic_bass": 32, "finger_bass": 33, "pick_bass": 34, "fretless_bass": 35,
    "synth_bass": 38,
    "violin": 40, "cello": 42, "harp": 46, "strings": 48, "slow_strings": 49,
    "choir": 52, "trumpet": 56, "trombone": 57, "brass": 61, "sax": 65,
    "oboe": 68, "clarinet": 71, "flute": 73, "recorder": 74, "whistle": 78, "ocarina": 79,
    "square": 80, "saw": 81, "pad": 88, "warm_pad": 89, "sitar": 104, "koto": 107,
    "shamisen": 106, "steel_drum": 114,
}
INSTRUMENT_JA = {
    "piano": "ピアノ", "epiano": "エレピ", "music_box": "オルゴール", "marimba": "マリンバ",
    "strings": "ストリングス", "flute": "フルート", "square": "ピコピコ音", "warm_pad": "シンセパッド",
}
DRUM_STYLES = ["none", "pop", "soft", "fast", "chip"]
CHORD_STYLES = ["pad", "pulse", "arp", "none"]

NOTE_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PC_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

CHORD_QUALITIES = {
    "": [0, 4, 7], "m": [0, 3, 7], "7": [0, 4, 7, 10], "m7": [0, 3, 7, 10],
    "maj7": [0, 4, 7, 11], "M7": [0, 4, 7, 11], "dim": [0, 3, 6], "aug": [0, 4, 8],
    "sus2": [0, 2, 7], "sus4": [0, 5, 7], "6": [0, 4, 7, 9], "m6": [0, 3, 7, 9],
    "add9": [0, 4, 7, 14], "m7b5": [0, 3, 6, 10], "9": [0, 4, 7, 10, 14],
    "7sus4": [0, 5, 7, 10], "dim7": [0, 3, 6, 9], "mM7": [0, 3, 7, 11],
}


class KanadeError(Exception):
    """指示ファイルの書き方のまちがい（日本語で説明する）"""


# ---------------------------------------------------------------- 解析
def parse_pc(name):
    m = re.fullmatch(r"([A-Ga-g])([#b♯♭]?)", name)
    if not m:
        raise KanadeError(f"音名「{name}」が読めません（例：C, F#, Bb）")
    pc = NOTE_BASE[m.group(1).upper()]
    acc = m.group(2)
    if acc in ("#", "♯"):
        pc += 1
    elif acc in ("b", "♭"):
        pc -= 1
    return pc % 12


def parse_note(tok):
    """'E4' → 64（C4=60）"""
    m = re.fullmatch(r"([A-Ga-g][#b♯♭]?)(-?\d)", tok)
    if not m:
        raise KanadeError(f"音「{tok}」が読めません（例：C4, F#5, Bb3, 休みは R）")
    letter, acc = m.group(1)[0].upper(), m.group(1)[1:]
    shift = 1 if acc in ("#", "♯") else -1 if acc in ("b", "♭") else 0
    return 12 * (int(m.group(2)) + 1) + NOTE_BASE[letter] + shift


def parse_chord(name):
    """'Am7' → (ルートの音, [音程…], ベース音) / 'N' や '-' は休み"""
    name = name.strip()
    if name in ("N", "-", "NC", "N.C."):
        return None
    bass = None
    if "/" in name:
        name, b = name.split("/", 1)
        bass = parse_pc(b)
    m = re.fullmatch(r"([A-G][#b♯♭]?)(.*)", name)
    if not m:
        raise KanadeError(f"コード「{name}」が読めません（例：C, Am, G7, Fmaj7, C/E）")
    root = parse_pc(m.group(1))
    q = m.group(2)
    if q not in CHORD_QUALITIES:
        raise KanadeError(f"コード「{name}」の種類「{q}」には対応していません。"
                          f"使えるもの：{', '.join(k or '(なし)' for k in CHORD_QUALITIES)}")
    return root, CHORD_QUALITIES[q], root if bass is None else bass


def parse_beats(s):
    try:
        if "/" in s:
            a, b = s.split("/")
            v = float(a) / float(b)
        else:
            v = float(s)
    except ValueError:
        raise KanadeError(f"長さ「{s}」が数字ではありません（例：1, 0.5, 1/3）")
    if v <= 0 or v > 64:
        raise KanadeError(f"長さ「{s}」がおかしいです")
    return v


def parse_melody(text):
    """'E4:1 D4:0.5 | R:1 C4+E4:2' → [(拍位置, 長さ拍, [音…])]"""
    notes = []
    pos = 0.0
    for tok in text.replace("|", " ").split():
        if ":" not in tok:
            raise KanadeError(f"メロディの「{tok}」に長さがありません（例：E4:1）")
        pitch, beats = tok.rsplit(":", 1)
        b = parse_beats(beats)
        if pitch.upper() != "R":
            notes.append((pos, b, [parse_note(p) for p in pitch.split("+")]))
        pos += b
    return notes, pos


def instrument(v, field):
    if isinstance(v, int) and 0 <= v <= 127:
        return v
    if isinstance(v, str) and v in INSTRUMENTS:
        return INSTRUMENTS[v]
    raise KanadeError(f"楽器「{v}」（{field}）が分かりません。使える名前：{', '.join(INSTRUMENTS)}")


def extract_json(text):
    """Claudeの返事などから .kanade のJSON部分だけを取り出す"""
    m = re.search(r"```(?:json|kanade)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        return m.group(1)
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        return text[a:b + 1]
    raise KanadeError("指示ファイル（{ から } まで）が見つかりません")


def loads(text):
    try:
        doc = json.loads(extract_json(text))
    except json.JSONDecodeError as e:
        raise KanadeError(f"JSONの書き方にまちがいがあります（{e.lineno}行目付近）：{e.msg}")
    if isinstance(doc, dict):
        doc.pop("for_claude", None)  # チャット用の説明は読み込み時に外す
    validate(doc)
    return doc


def load(path):
    with open(path, encoding="utf-8") as f:
        return loads(f.read())


def dump(doc, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_text(doc))


def to_text(doc):
    """読みやすいJSON（各小節やメロディは1行にまとめる）"""
    return json.dumps(doc, ensure_ascii=False, indent=2)


def validate(doc):
    if not isinstance(doc, dict):
        raise KanadeError("指示ファイルの中身が { } で囲まれていません")
    if doc.get("format", FORMAT_NAME) != FORMAT_NAME:
        raise KanadeError("かなで窓の指示ファイルではありません（format が kanade ではない）")
    tempo = doc.get("tempo", 100)
    if not isinstance(tempo, (int, float)) or not 30 <= tempo <= 260:
        raise KanadeError("tempo は 30〜260 の数字にしてください")
    sections = doc.get("sections")
    if not isinstance(sections, dict) or not sections:
        raise KanadeError("sections（曲の部分）がありません")
    for name, sec in sections.items():
        where = f"部分「{name}」"
        if not isinstance(sec, dict):
            raise KanadeError(f"{where} の書き方がおかしいです")
        chords = sec.get("chords", [])
        if not isinstance(chords, list):
            raise KanadeError(f"{where} の chords は [\"C\", \"G\"] のようなリストにしてください")
        for bar in chords:
            for c in str(bar).split():
                try:
                    parse_chord(c)
                except KanadeError as e:
                    raise KanadeError(f"{where}：{e}")
        if "melody" in sec:
            try:
                parse_melody(str(sec["melody"]))
            except KanadeError as e:
                raise KanadeError(f"{where} のメロディ：{e}")
        if not chords and not sec.get("melody"):
            raise KanadeError(f"{where} にコードもメロディもありません")
        for key, allowed in (("drums", DRUM_STYLES), ("chord_style", CHORD_STYLES)):
            if key in sec and sec[key] not in allowed:
                raise KanadeError(f"{where} の {key} は {', '.join(allowed)} のどれかにしてください")
    structure = doc.get("structure", list(sections))
    for s in structure:
        if s not in sections:
            raise KanadeError(f"structure にある「{s}」が sections にありません")
    inst = doc.get("instruments", {})
    for k, v in inst.items():
        if k == "drums":
            if v not in DRUM_STYLES:
                raise KanadeError(f"drums は {', '.join(DRUM_STYLES)} のどれかにしてください")
        else:
            instrument(v, k)
    if doc.get("chord_style", "pad") not in CHORD_STYLES:
        raise KanadeError(f"chord_style は {', '.join(CHORD_STYLES)} のどれかにしてください")


# ---------------------------------------------------------------- MIDI
class _Song:
    def __init__(self):
        self.events = []

    def note(self, ch, pitch, start, length, vel):
        pitch = max(0, min(127, int(pitch)))
        vel = max(1, min(127, int(vel)))
        self.events.append((int(start), 1, bytes([0x90 | ch, pitch, vel])))
        self.events.append((int(start + max(10, length)), 0, bytes([0x80 | ch, pitch, 0])))

    def raw(self, tick, data):
        self.events.append((int(tick), 0, data))

    def write(self, path):
        evs = sorted(self.events, key=lambda e: (e[0], e[1]))
        body = bytearray()
        last = 0
        for tick, _, data in evs:
            body += _varlen(tick - last) + data
            last = tick
        body += _varlen(0) + b"\xff\x2f\x00"
        with open(path, "wb") as f:
            f.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ))
            f.write(b"MTrk" + struct.pack(">I", len(body)) + body)


def _varlen(v):
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.insert(0, (v & 0x7F) | 0x80)
        v >>= 7
    return bytes(out)


CH_MELODY, CH_CHORD, CH_BASS, CH_DRUM = 0, 1, 2, 9
KICK, SNARE, RIM, CLAP, HAT, OHAT, CRASH, SHAKER = 36, 38, 37, 39, 42, 46, 49, 70


def section_bars(sec):
    """部分の小節数（コードの小節数とメロディの長さの大きいほう）"""
    nb = len(sec.get("chords", []))
    if sec.get("melody"):
        _, beats = parse_melody(str(sec["melody"]))
        nb = max(nb, math.ceil(beats / 4 - 1e-6))
    return max(1, nb)


def song_seconds(doc, order=None):
    order = order or doc.get("structure", list(doc["sections"]))
    bars = sum(section_bars(doc["sections"][s]) for s in order)
    return bars * 4 * 60.0 / doc.get("tempo", 100)


def plan_order(doc, fit_seconds=None):
    """曲の並び。fit_seconds があれば、その長さになるまで本体をくり返す"""
    order = list(doc.get("structure", list(doc["sections"])))
    if not fit_seconds or song_seconds(doc, order) >= fit_seconds:
        return order
    # 最初の intro と最後の ending はくり返さない
    head = [order[0]] if order and order[0].lower().startswith("intro") and len(order) > 1 else []
    tail = [order[-1]] if order and order[-1].lower().startswith(("ending", "outro")) and len(order) > 1 else []
    body = order[len(head):len(order) - len(tail)] or order
    out = head + list(body)
    while song_seconds(doc, out + tail) < fit_seconds:
        out += body
    return out + tail


def to_midi(doc, path, fit_seconds=None, ending="fade", seed=0, markers=None):
    """指示ファイルをMIDIにする。曲の長さ（秒）を返す。
    markers にリストを渡すと、(始まりの秒, 部分の名前) を書き込む"""
    validate(doc)
    rnd = random.Random(seed)
    tempo = doc.get("tempo", 100)
    inst = doc.get("instruments", {})
    s = _Song()
    s.raw(0, b"\xff\x51\x03" + int(60_000_000 / tempo).to_bytes(3, "big"))
    s.raw(0, b"\xff\x58\x04\x04\x02\x18\x08")
    for ch, key, default, vol in ((CH_MELODY, "melody", "piano", 100),
                                  (CH_CHORD, "chords", "epiano", 76),
                                  (CH_BASS, "bass", "finger_bass", 96)):
        s.raw(0, bytes([0xC0 | ch, instrument(inst.get(key, default), key)]))
        s.raw(0, bytes([0xB0 | ch, 7, vol]))
        s.raw(0, bytes([0xB0 | ch, 91, 55]))
    s.raw(0, bytes([0xB0 | CH_DRUM, 7, 88]))
    base_drums = inst.get("drums", "pop")
    base_style = doc.get("chord_style", "pad")

    if ending == "end" and fit_seconds:
        fit_seconds -= 4 * 60.0 / tempo  # 最後の和音の1小節ぶん
    order = plan_order(doc, fit_seconds)
    if ending == "fade" and fit_seconds:
        # フェードアウトの余白として1小節ぶん長めに
        while song_seconds(doc, order) < fit_seconds + 4 * 60.0 / tempo:
            order.append(order[-1])

    max_bars = None
    if ending == "end" and fit_seconds:
        max_bars = max(1, math.ceil(fit_seconds / (4 * 60.0 / tempo) - 1e-6))

    t = 0
    bar_index = 0
    last_root = 0
    for si, name in enumerate(order):
        sec = doc["sections"][name]
        nb = section_bars(sec)
        if markers is not None and (max_bars is None or bar_index < max_bars):
            markers.append((t / PPQ * 60.0 / tempo, name))
        if max_bars is not None:
            if bar_index >= max_bars:
                break
            nb = min(nb, max_bars - bar_index)
        chords = sec.get("chords", []) or ["N"]
        drums = sec.get("drums", base_drums)
        style = sec.get("chord_style", base_style)
        for b in range(nb):
            t0 = t + b * BAR
            bar = str(chords[b % len(chords)]).split()
            span = BAR // len(bar)
            for ci, cname in enumerate(bar):
                c = parse_chord(cname)
                if c is None:
                    continue
                root, ivs, bass = c
                last_root = root
                start = t0 + ci * span
                voicing = [55 + ((root - 7) % 12) + iv for iv in ivs]
                _chords(s, rnd, style, voicing, start, span)
                if sec.get("bass", "on") != "off":
                    _bass(s, rnd, drums, 36 + ((bass - 4) % 12), start, span)
            first = (b == 0 and si > 0 and order[si - 1] != name)
            _drums(s, rnd, drums, t0, first, b == nb - 1)
            bar_index += 1
        for pos, beats, pitches in parse_melody(str(sec.get("melody", "")))[0]:
            if pos >= nb * 4 - 1e-6:
                break
            beats = min(beats, nb * 4 - pos)
            for p in pitches:
                strong = abs(pos % 2) < 1e-6
                s.note(CH_MELODY, p, t + pos * BEAT, beats * BEAT * 0.92,
                       (88 if strong else 74) + rnd.randint(-5, 5))
        t += nb * BAR

    if ending == "end":
        # 最後に主和音を鳴らして終わる
        key_root = parse_pc(doc.get("key", PC_NAMES[last_root]).replace("m", "") or "C")
        minor = doc.get("scale") == "minor" or str(doc.get("key", "")).endswith("m")
        ivs = [0, 3, 7] if minor else [0, 4, 7]
        for iv in ivs:
            s.note(CH_CHORD, 55 + ((key_root - 7) % 12) + iv, t, BAR * 0.95, 80)
        s.note(CH_MELODY, 67 + ((key_root - 7) % 12), t, BAR * 0.9, 80)
        s.note(CH_BASS, 36 + ((key_root - 4) % 12), t, BAR * 0.95, 92)
        if base_drums != "none":
            s.note(CH_DRUM, CRASH, t, BEAT, 90)
            s.note(CH_DRUM, KICK, t, BEAT, 95)
        t += BAR

    s.write(path)
    return t / PPQ * 60.0 / tempo


def _chords(s, rnd, style, chord, t0, span):
    if style == "none":
        return
    if style == "pad":
        for n in chord:
            s.note(CH_CHORD, n, t0, span * 0.98, 62)
    elif style == "pulse":
        for k in range(span // (BEAT // 2)):
            for n in chord[:3]:
                s.note(CH_CHORD, n, t0 + k * BEAT // 2, BEAT * 0.4, 58 + (8 if k % 2 == 0 else 0))
    else:  # arp
        order = chord + [chord[0] + 12]
        seq = order + order[-2:0:-1]
        for k in range(span // (BEAT // 2)):
            s.note(CH_CHORD, seq[k % len(seq)], t0 + k * BEAT // 2, BEAT * 0.45, 60 + rnd.randint(-5, 5))


def _bass(s, rnd, drums, broot, t0, span):
    beats = span // BEAT
    if drums == "none":
        s.note(CH_BASS, broot, t0, span * 0.95, 85)
    elif drums in ("fast", "chip"):
        for k in range(beats * 2):
            n = broot + (12 if k % 2 == 1 and drums == "chip" else 0)
            s.note(CH_BASS, n, t0 + k * BEAT // 2, BEAT * 0.4, 90 if k % 2 == 0 else 76)
    elif beats >= 4:
        pattern = [(0, BEAT * 1.5), (BEAT * 1.5, BEAT // 2), (BEAT * 2, BEAT), (BEAT * 3, BEAT)]
        for k, (pos, ln) in enumerate(pattern):
            n = broot + (7 if k == 3 and rnd.random() < 0.5 else 0)
            s.note(CH_BASS, n, t0 + pos, ln * 0.9, 92 if k == 0 else 78)
    else:
        for k in range(beats):
            s.note(CH_BASS, broot, t0 + k * BEAT, BEAT * 0.9, 88 if k == 0 else 76)


def _drums(s, rnd, style, t0, crash, fill):
    h = lambda: rnd.randint(-8, 8)
    if style == "none":
        return
    if crash:
        s.note(CH_DRUM, CRASH, t0, BEAT, 85)
    if style == "pop":
        for b in range(4):
            if b in (0, 2):
                s.note(CH_DRUM, KICK, t0 + b * BEAT, BEAT // 2, 100 + h())
            else:
                s.note(CH_DRUM, SNARE, t0 + b * BEAT, BEAT // 2, 92 + h())
        s.note(CH_DRUM, KICK, t0 + BEAT * 2 + BEAT // 2, BEAT // 2, 80 + h())
        for e in range(8):
            s.note(CH_DRUM, HAT, t0 + e * BEAT // 2, BEAT // 4, (70 if e % 2 == 0 else 52) + h())
    elif style == "soft":
        s.note(CH_DRUM, KICK, t0, BEAT // 2, 80 + h())
        s.note(CH_DRUM, KICK, t0 + BEAT * 2 + BEAT // 2, BEAT // 2, 65 + h())
        s.note(CH_DRUM, RIM, t0 + BEAT, BEAT // 2, 60 + h())
        s.note(CH_DRUM, RIM, t0 + BEAT * 3, BEAT // 2, 62 + h())
        for b in range(4):
            s.note(CH_DRUM, HAT, t0 + b * BEAT, BEAT // 4, 48 + h())
    elif style == "fast":
        for b in range(4):
            s.note(CH_DRUM, KICK, t0 + b * BEAT, BEAT // 2, 100 + h())
            if b % 2 == 1:
                s.note(CH_DRUM, CLAP, t0 + b * BEAT, BEAT // 2, 92 + h())
        for e in range(16):
            s.note(CH_DRUM, HAT, t0 + e * BEAT // 4, BEAT // 8, (66 if e % 2 == 0 else 46) + h())
    elif style == "chip":
        for b in range(4):
            s.note(CH_DRUM, KICK if b % 2 == 0 else SNARE, t0 + b * BEAT, BEAT // 2, 100 if b % 2 == 0 else 85)
    if fill and style in ("pop", "fast", "soft"):
        for i in range(4):
            s.note(CH_DRUM, SNARE, t0 + BEAT * 3 + i * BEAT // 4, BEAT // 8, 62 + i * 8)


# ---------------------------------------------------------------- 名前づけ
def pitch_name(p):
    return f"{PC_NAMES[p % 12]}{p // 12 - 1}"


def chord_name(pitches):
    """音の並び（ルートが最初）からコード名を作る"""
    root = pitches[0] % 12
    ivs = sorted({(p - pitches[0]) % 12 for p in pitches})
    for q, qi in CHORD_QUALITIES.items():
        if q == "M7":
            continue
        if sorted({i % 12 for i in qi}) == ivs:
            return PC_NAMES[root] + q
    return PC_NAMES[root]


def fmt_beats(b):
    if abs(b - round(b)) < 1e-6:
        return str(int(round(b)))
    return f"{b:g}"


# ---------------------------------------------------------------- Claude向け
CLAUDE_GUIDE = """あなたは作曲の手伝いをします。以下の「かなで窓」形式（.kanade、JSON）で曲を書いてください。
返事は ```json で始まるコードブロック1つだけにしてください。

【形式】
{
  "format": "kanade", "version": 1,
  "title": "曲名", "tempo": 100, "key": "C", "scale": "major",
  "instruments": {"melody": "piano", "chords": "epiano", "bass": "finger_bass", "drums": "pop"},
  "chord_style": "arp",
  "sections": {
    "intro": {"chords": ["C", "G", "Am", "F"], "drums": "none"},
    "A": {"chords": ["C", "G", "Am", "F"], "melody": "E4:1 D4:1 C4:2 | G4:1.5 E4:0.5 D4:2 | ..."},
    "ending": {"chords": ["F", "G", "C", "C"]}
  },
  "structure": ["intro", "A", "A", "ending"]
}

【決まり】
- 拍子は4/4。chords は1小節に1つ。1小節に2つなら "C G" のように空白で区切る（半分ずつ）
- コード：C, Am, G7, Fmaj7, Dm7, Bm7b5, Csus4, C/E など
- メロディ：「音名オクターブ:拍数」を空白で並べる。C4が真ん中のド。休みは R:1。和音は C4+E4:2
- 拍数は 1=4分音符、0.5=8分音符、2=2分音符、1/3=3連符。| は小節の区切り（見やすさ用）
- 各部分のメロディの合計拍数は「小節数×4」にそろえる
- instruments（楽器）：%INSTRUMENTS%
- drums：none / pop / soft / fast / chip（部分ごとに "drums" で変更可）
- chord_style（伴奏）：pad（のばす）/ pulse（刻む）/ arp（分散和音）/ none
- 部分ごとに "bass": "off" でベースを止められる
- BGMは動画の声のじゃまにならないよう、メロディの音域は C4〜C6 くらいに

【お願い】
"""


def claude_prompt(request):
    names = ", ".join(INSTRUMENTS)
    return CLAUDE_GUIDE.replace("%INSTRUMENTS%", names) + request.strip() + "\n"


CHAT_MESSAGE = ("添付のかなで窓の指示ファイルを読んで、中の for_claude.request のとおりに作ってください。"
                "書き方は for_claude.how_to_write に従い、できた曲は .kanade ファイルで返してください"
                "（for_claude の部分は消してください）。")


def chat_doc(request, current_doc=None):
    """チャットに添付する指示ファイル：頼みごとと書き方の説明を中に入れる"""
    guide = claude_prompt("（request に書いてあります）")
    doc = {"format": FORMAT_NAME, "version": FORMAT_VERSION}
    if current_doc is not None:
        doc.update({k: v for k, v in current_doc.items() if k != "for_claude"})
    doc["for_claude"] = {
        "request": request.strip(),
        "how_to_write": [ln for ln in guide.splitlines() if ln.strip()],
    }
    return doc
