# かなで窓（KanadeMado）

動画のBGMをかんたんに作るUbuntu用ソフト（窓シリーズ）。

## 雰囲気から作る
1. 雰囲気を選ぶ（明るい／しっとり／解説動画向け／わくわく／ふしぎ／レトロゲーム）
2. 長さを決める（動画ファイルから長さを取ることもできます）
3. 「曲を作る」→ 試聴 → 気に入らなければ「別の曲にする」
4. MP3 / WAV で保存（~/Music/KanadeMado）

## 鼻歌から作る（v0.3.0〜）
- 「🎤 鼻歌から作る」で録音するか、スマホのボイスメモ（m4a・mp3など）を選ぶ
- 音の高さ・長さを読み取り、全体の音程のずれを直して、調とテンポを見つけます
- 小節ごとにコードを付けて、そのまま鳴らせます。Claudeに「整えて」と頼むのもおすすめ
- 鼻歌の録音は ~/Music/KanadeMado/鼻歌 に控えが残ります

## 指示ファイル（.kanade）から作る（v0.2.0〜）
- 「🤖 Claudeに頼む」：頼み文をコピー → Claudeのチャットに貼る → 返事を貼り戻す
  - 新しく作る／今の曲を整える／今の曲の続きを作る、を選べます
- 「📎 チャット用ファイルを作る」（v0.2.1）：頼みごとと書き方の説明を入れた .kanade.json を作ります。
  Claudeのチャットに添付して送り、返ってきた .kanade を「⬇ ダウンロードから開く」で開きます
- 「📂 指示ファイルを開く」「📋 貼り付けて読み込む」
- 試聴はシークバー付き（v0.2.2）：部分（intro・A・B…）ごとに色分け。クリックでその場所から再生、スペースキーで再生／一時停止
- 「🔍 中身を見る・直す」で、その場で書き直して鳴らせます
- 「📄 指示ファイルで保存」：作った曲を .kanade で残せます（雰囲気から作った曲も）
- .kanade ファイルはダブルクリックで開けます

書き方は [KANADE_FORMAT.md](KANADE_FORMAT.md)、見本は `examples/hajimari.kanade`。

作った曲は自作曲なので、YouTube動画で安心して使えます。

## 必要なもの
```
sudo apt install fluidsynth fluid-soundfont-gm ffmpeg python3-numpy alsa-utils
pip install --user --break-system-packages PySide6
```

## 起動（DEBを入れない場合）
```
python3 -m kanademado.main
```

## これから
- v0.4.0 楽譜の書き出し（MusicXML / PDF）

## ライセンス
MIT
