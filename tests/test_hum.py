import sys; sys.path.insert(0, ".")
from tests.make_hum import hum
from kanademado import hum as H, kanade
# 1. 長調：G major (G4=67)、テンポ96、8分音符あり、同じ音の連続あり
mel1 = [(67,1),(67,0.5),(69,0.5),(71,1),(74,1),(72,2),(71,1),(69,1),(67,1),(69,0.5),(71,0.5),(72,1),(71,1),(69,3),("R",1),
        (71,1),(71,0.5),(72,0.5),(74,1),(79,1),(78,2),(76,1),(74,1),(72,1),(71,1),(69,1),(71,1),(67,4)]
# 2. 短調・低い声（男性の鼻歌、1オクターブ下）テンポ76
mel2 = [(64,1.5),(67,0.5),(71,1),(69,1),(67,2),(66,2),(64,1),(66,1),(67,1),(69,1),(71,4),
        (72,1.5),(71,0.5),(69,1),(67,1),(66,2),(63,2),(64,4)]
for name, mel, bpm, octv, det in (("major", mel1, 96, 0, -30), ("minor-low", mel2, 76, -1, 40)):
    path = hum(mel, bpm, detune_cents=det, octave=octv, path=f"/tmp/hum_{name}.wav")
    doc, info = H.transcribe(path)
    sec = doc["sections"]["hum"]
    print(f"== {name}: {info}")
    print("chords:", sec["chords"])
    print("melody:", sec["melody"])
    want = [p for p, _ in mel if p != "R"]
    got = [kanade.parse_note(t.split(":")[0]) for t in sec["melody"].replace("|", " ").split() if not t.startswith("R")]
    # 小節をまたいで分けた音は同じ音が続くので、比較用に音の並びで比べる
    sh = got[0] - want[0]
    ok = [g - sh for g in got] == want
    print("pitch seq ok:", ok, len(want), len(got))
    if not ok:
        print(" want", want); print(" got ", [g - sh for g in got])
