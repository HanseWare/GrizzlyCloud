#!/bin/sh
# Build the standalone converter, without linking the application to libav*.
set -eu
cd /sources
sha256sum ffmpeg-*.tar.xz opus-*.tar.gz > SHA256SUMS
gpg --batch --dearmor -o /tmp/ffmpeg.gpg ffmpeg-devel.asc
gpgv --status-fd 1 --keyring /tmp/ffmpeg.gpg ffmpeg-9.1.tar.xz.asc ffmpeg-9.1.tar.xz > /tmp/verified
grep -q 'VALIDSIG FCF986EA15E6E293A5644F10B4322F04D67658D8 ' /tmp/verified

jobs=$(nproc)
if [ "$jobs" -gt 8 ]; then jobs=8; fi
case "$TARGETARCH" in
    amd64) arch=x86_64 ;;
    arm64) arch=aarch64 ;;
    *) echo "Unsupported target $TARGETARCH" >&2; exit 1 ;;
esac
target="$arch-linux-gnu"
export PKG_CONFIG_LIBDIR=/opt/opus/lib/pkgconfig
mkdir /tmp/opus /tmp/ffmpeg /out
tar -xzf opus-1.6.1.tar.gz --strip-components=1 -C /tmp/opus
tar -xJf ffmpeg-9.1.tar.xz --strip-components=1 -C /tmp/ffmpeg
cd /tmp/opus
./configure --prefix=/opt/opus --host="$target" --build="$(gcc -dumpmachine)" \
    --enable-static --disable-shared --disable-doc --disable-extra-programs
make -j"$jobs" install
cp COPYING /sources/OPUS-COPYING
cd /tmp/ffmpeg
if [ "$BUILDARCH" != "$TARGETARCH" ]; then
    set -- --enable-cross-compile --target-os=linux --arch="$arch" --cross-prefix="$target-"
else
    set --
fi
./configure "$@" --pkg-config=pkg-config --pkg-config-flags=--static \
    --disable-autodetect --disable-network --disable-doc --disable-debug \
    --disable-ffplay --disable-ffprobe --disable-everything --disable-avdevice \
    --disable-gpl --disable-nonfree --disable-version3 \
    --enable-ffmpeg --enable-protocol=file --enable-libopus --enable-encoder=libopus \
    --enable-muxer=ogg,ffmetadata --enable-demuxer=mp3,flac,mov,ogg,wav \
    --enable-parser=aac,aac_latm,flac,mpegaudio,opus,vorbis \
    --enable-decoder=aac,aac_fixed,alac,flac,mp3,mp3float,opus,vorbis,pcm_* \
    --enable-filter=abuffer,abuffersink,anull,aresample,aformat,asetpts,apad,atrim,concat
grep -Fx '#define FFMPEG_LICENSE "LGPL version 2.1 or later"' config.h
make -j"$jobs" ffmpeg
cp ffmpeg /out/ffmpeg
cp COPYING.LGPLv2.1 /sources/FFMPEG-LGPL-2.1
cp LICENSE.md /sources/FFMPEG-LICENSE.md
cp config.h /sources/FFMPEG-CONFIG.h
cd /sources
sha256sum /out/ffmpeg | sed 's@/out/ffmpeg@/usr/local/bin/ffmpeg@' > BINARY.sha256
