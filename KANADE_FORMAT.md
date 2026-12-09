# 指示ファイル（.kanade）の書き方

かなで窓の曲は、JSON形式の「指示ファイル」で書けます。
Claudeに頼むときは、かなで窓の「🤖 Claudeに頼む」で次の説明が自動でコピーされます。

```
あなたは作曲の手伝いをします。以下の「かなで窓」形式（.kanade、JSON）で曲を書いてください。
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
- instruments（楽器）：piano, bright_piano, epiano, harpsichord, celesta, glockenspiel, music_box, vibraphone, marimba, xylophone, organ, accordion, harmonica, nylon_guitar, steel_guitar, clean_guitar, overdrive_guitar, distortion_guitar, acoustic_bass, finger_bass, pick_bass, fretless_bass, synth_bass, violin, cello, harp, strings, slow_strings, choir, trumpet, trombone, brass, sax, oboe, clarinet, flute, recorder, whistle, ocarina, square, saw, pad, warm_pad, sitar, koto, shamisen, steel_drum
- drums：none / pop / soft / fast / chip（部分ごとに "drums" で変更可）
- chord_style（伴奏）：pad（のばす）/ pulse（刻む）/ arp（分散和音）/ none
- 部分ごとに "bass": "off" でベースを止められる
- BGMは動画の声のじゃまにならないよう、メロディの音域は C4〜C6 くらいに

【お願い】
（ここにお願いを書く）
```

見本：`examples/hajimari.kanade`
