#!/bin/bash
# Writes the phone app's icons from the Kollab mark in desktop/app-icon.svg (#1971):
# the iOS icon set (full-bleed and opaque, iOS rounds the corners itself) and the
# Android launcher images. Needs rsvg-convert and magick. Run it after the mark changes.
set -euo pipefail
cd "$(dirname "$0")/.."

mark='<svg x="X" y="Y" width="W" height="H" viewBox="150 423 1200 654.02" fill="#fff"><path d="M150 903.46 821.26 423H1350L623.56 813.8l263.22 263.22H685.63L384.48 903.46Z"/><path d="m297.89 726.61 359.29-257.16H375.29Z"/></svg>'
grep -q 'M150 903.46 821.26 423H1350L623.56 813.8l263.22 263.22H685.63L384.48 903.46Z' app-icon.svg ||
  { echo "app-icon.svg changed: copy its mark into this script" >&2; exit 1; }

work=$(mktemp -d)
trap 'find "$work" -delete' EXIT

# name, background shape, mark width (the mark is 1200 x 654.02)
master() {
  local width=$3 height
  height=$(awk "BEGIN { printf \"%.2f\", $width * 654.02 / 1200 }")
  local placed=${mark/X/$(awk "BEGIN { print (1024 - $width) / 2 }")}
  placed=${placed/Y/$(awk "BEGIN { print (1024 - $height) / 2 }")}
  placed=${placed/W/$width}
  placed=${placed/H/$height}
  echo "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 1024 1024\">$2$placed</svg>" |
    rsvg-convert -w 1024 -h 1024 -o "$work/$1.png"
}
master ios '<rect width="1024" height="1024" fill="#09090b"/>' 696
master launcher '<rect width="1024" height="1024" rx="229" fill="#09090b"/>' 696
master round '<circle cx="512" cy="512" r="512" fill="#09090b"/>' 640
# Android crops the foreground to its middle two thirds.
master foreground '' 480

ios=src-tauri/gen/apple/Assets.xcassets/AppIcon.appiconset
python3 - "$ios/Contents.json" <<'PY' | while read -r name size; do
import json, sys
for image in json.load(open(sys.argv[1]))["images"]:
    print(image["filename"], round(float(image["size"].split("x")[0]) * int(image["scale"][0])))
PY
  magick "$work/ios.png" -resize "${size}x${size}" -alpha off -strip "PNG24:$ios/$name"
done

res=src-tauri/gen/android/app/src/main/res
for entry in mdpi:48 hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do
  dir=$res/mipmap-${entry%%:*} size=${entry##*:}
  magick "$work/launcher.png" -resize "${size}x${size}" -strip "PNG32:$dir/ic_launcher.png"
  magick "$work/round.png" -resize "${size}x${size}" -strip "PNG32:$dir/ic_launcher_round.png"
  fore=$((size * 108 / 48))
  magick "$work/foreground.png" -resize "${fore}x${fore}" -strip "PNG32:$dir/ic_launcher_foreground.png"
done
