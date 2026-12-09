"""指示ファイル → MIDI → 音声（FluidSynth）→ 仕上げ（ffmpeg）"""
import json
import os
import shutil
import subprocess

from . import kanade

SOUNDFONTS = [
    "/usr/share/sounds/sf2/FluidR3_GM.sf2",
    "/usr/share/soundfonts/FluidR3_GM.sf2",
    "/usr/share/sounds/sf2/default-GM.sf2",
    "/usr/share/soundfonts/default.sf2",
]


def find_soundfont():
    for p in SOUNDFONTS:
        if os.path.exists(p):
            return p
    return None


def missing_tools():
    """足りない部品を (説明, aptパッケージ名) のリストで返す"""
    out = []
    if not shutil.which("fluidsynth"):
        out.append(("音を鳴らす部品 FluidSynth", "fluidsynth"))
    if not find_soundfont():
        out.append(("楽器の音色データ", "fluid-soundfont-gm"))
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        out.append(("音声の仕上げ部品 ffmpeg", "ffmpeg"))
    return out


def midi_to_wav(mid, wav, sample_rate=44100):
    cmd = ["fluidsynth", "-ni", "-g", "0.6", "-r", str(sample_rate),
           "-F", wav, "-T", "wav", find_soundfont(), mid]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(wav):
        raise RuntimeError("FluidSynthで音にできませんでした:\n" + r.stderr[-800:])


def finish(raw_wav, out_path, seconds=None, ending="fade", fade_sec=3.0, song_len=None):
    """長さをそろえ、フェードと音量の調整をして書き出す（拡張子で形式が決まる）"""
    filters = ["afade=t=in:st=0:d=0.05"]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", raw_wav]
    if ending != "fade" and song_len:
        # 最後の和音の余韻を少し残して切る
        total = song_len + 2.0
        filters.append(f"afade=t=out:st={total - 1.5:.2f}:d=1.5")
        cmd += ["-t", f"{total:.2f}"]
    elif ending == "fade" and seconds:
        fade_sec = min(fade_sec, max(1.0, seconds / 4))
        filters.append(f"afade=t=out:st={seconds - fade_sec:.2f}:d={fade_sec:.2f}")
        cmd += ["-t", f"{seconds:.2f}"]
    filters.append("loudnorm=I=-18:TP=-1.5:LRA=11")
    cmd += ["-af", ",".join(filters), "-ar", "44100"]
    if out_path.lower().endswith(".mp3"):
        cmd += ["-codec:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(out_path)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpegで仕上げられませんでした:\n" + r.stderr[-800:])


def render_doc(doc, workdir, out_name, seconds=None, ending="fade", seed=0, markers=None):
    """指示ファイルを音声（WAV）にして、(パス, 長さ秒) を返す"""
    mid = os.path.join(workdir, "song.mid")
    raw = os.path.join(workdir, "song_raw.wav")
    out = os.path.join(workdir, out_name)
    song_len = kanade.to_midi(doc, mid, seconds, ending, seed, markers)
    midi_to_wav(mid, raw)
    finish(raw, out, seconds, ending, song_len=song_len)
    return out, media_duration(out) or (seconds or 0)


def media_duration(path):
    """動画や音声の長さ（秒）を調べる"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "json", path], capture_output=True, text=True)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return None
