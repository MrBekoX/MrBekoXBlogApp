#!/usr/bin/env bash
set -euo pipefail

[[ $# == 1 ]] || { echo 'Usage: build-apng-ffmpeg.sh INSTALL_DIRECTORY' >&2; exit 2; }
version=8.1.4
archive="ffmpeg-$version.tar.xz"
# The release signature was verified against FFmpeg's published PGP fingerprint.
archive_sha256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac
install -d -- "$1"
destination=$(realpath -- "$1")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd -- "$work"

curl --fail --silent --show-error --retry 2 --max-time 120 --proto '=https' \
    "https://ffmpeg.org/releases/$archive" -o "$archive"
printf '%s  %s\n' "$archive_sha256" "$archive" | sha256sum --check --strict
tar --extract --xz --file "$archive"
cd -- "ffmpeg-$version"

# Build just the decoder and raw frame output used by the APNG worker path.
# The binary has neither network protocols nor GPL/nonfree components enabled.
./configure \
    --prefix="$destination" \
    --disable-everything --disable-autodetect --disable-network \
    --disable-gpl --disable-nonfree --disable-ffplay --disable-ffprobe \
    --disable-doc --disable-debug --disable-x86asm --enable-small \
    --enable-zlib --enable-swscale \
    --enable-protocol=file,pipe --enable-demuxer=apng --enable-decoder=apng \
    --enable-encoder=rawvideo --enable-muxer=rawvideo \
    --enable-filter=scale,format,null,buffer,buffersink

jobs=$(nproc)
(( jobs <= 4 )) || jobs=4
make -j"$jobs" ffmpeg
install -D -m 0755 ffmpeg "$destination/bin/ffmpeg"

# Retain the exact corresponding source alongside the distributed executable.
doc_dir="$destination/share/doc/blogapp-ffmpeg"
install -d "$doc_dir"
install -m 0644 COPYING.LGPLv2.1 "$work/$archive" "$doc_dir/"
"$destination/bin/ffmpeg" -hide_banner -version
