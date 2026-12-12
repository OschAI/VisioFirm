#!/usr/bin/env bash
# Re-encode the raw Playwright captures for the wiki.
#
# Playwright writes VP8/VP9 at whatever bitrate it likes -- around 350 KB per
# second, which is far more than a screencast of mostly-static UI needs. This
# pass targets a size a wiki page can carry while keeping text crisp, and
# writes a poster frame for each clip, carrying its caption files along.
#
#   tools/tutorial/encode.sh <raw-dir> <output-dir>
set -euo pipefail

raw="${1:?usage: encode.sh <raw-dir> <output-dir>}"
out="${2:?usage: encode.sh <raw-dir> <output-dir>}"
mkdir -p "$out"

for source in "$raw"/*.webm; do
    [ -e "$source" ] || continue
    name="$(basename "$source" .webm)"

    # 720p at crf 36, VP9 constant quality. Screencasts are flat colour and
    # sharp edges, so quality holds far above what that number would give for
    # camera footage, and the result is small enough to live in the repo.
    # -deadline good with two passes would be smaller again, at several times
    # the encode time; this is the balance for files regenerated often.
    ffmpeg -y -loglevel error -i "$source" \
        -vf "scale=1280:-2:flags=lanczos" \
        -c:v libvpx-vp9 -crf 36 -b:v 0 -row-mt 1 -threads 4 \
        -pix_fmt yuv420p -g 120 -an \
        -metadata title="VisioFirm — $name" \
        "$out/$name.webm"

    # Captions and chapters stay separate text tracks, so viewers can hide them.
    for track in "$raw/$name".vtt "$raw/$name".chapters.vtt; do
        [ -e "$track" ] && cp "$track" "$out/"
    done

    # A poster so the player shows something before it is pressed.
    ffmpeg -y -loglevel error -ss 2 -i "$out/$name.webm" \
        -frames:v 1 -vf scale=720:-2 "$out/$name.jpg"

    printf '  %-14s %6s  ->  %6s  (+ poster)\n' "$name.webm" \
        "$(du -h "$source" | cut -f1)" "$(du -h "$out/$name.webm" | cut -f1)"
done
