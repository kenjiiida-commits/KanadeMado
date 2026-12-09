#!/bin/sh
# かなで窓のDEBパッケージを作る
set -e
VER=$(python3 -c "import re;print(re.search(r'VERSION = \"(.+?)\"', open('kanademado/main.py').read()).group(1))")
B=build/kanademado_${VER}_all
rm -rf "$B"
mkdir -p "$B/DEBIAN" "$B/usr/bin" "$B/usr/share/kanademado/kanademado" "$B/usr/share/kanademado/examples" "$B/usr/share/applications" "$B/usr/share/mime/packages"
cp kanademado/*.py "$B/usr/share/kanademado/kanademado/"
install -m 755 packaging/kanademado "$B/usr/bin/kanademado"
cp packaging/kanademado.desktop "$B/usr/share/applications/"
cp packaging/kanademado-mime.xml "$B/usr/share/mime/packages/kanademado.xml"
cp examples/*.kanade "$B/usr/share/kanademado/examples/"
cat > "$B/DEBIAN/postinst" <<PI
#!/bin/sh
set -e
update-mime-database /usr/share/mime >/dev/null 2>&1 || true
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
PI
cp "$B/DEBIAN/postinst" "$B/DEBIAN/postrm"
chmod 755 "$B/DEBIAN/postinst" "$B/DEBIAN/postrm"
cat > "$B/DEBIAN/control" <<CTL
Package: kanademado
Version: $VER
Section: sound
Priority: optional
Architecture: all
Depends: python3, python3-numpy, fluidsynth, fluid-soundfont-gm, ffmpeg
Recommends: alsa-utils
Maintainer: Kenji Iida <kenjiiida2210@gmail.com>
Homepage: https://github.com/kenjiiida-commits/KanadeMado
Description: Easy background music maker for videos (Mado series)
 KanadeMado creates original background music for YouTube videos.
 Choose a mood and a length, press one button, and get MP3 or WAV.
 Songs can also be written as .kanade files, for example with Claude.
 Hum a melody and KanadeMado turns it into notes and chords.
 Requires PySide6 (pip install --user PySide6).
CTL
dpkg-deb --root-owner-group --build "$B" >/dev/null
echo "できました: $B.deb"
