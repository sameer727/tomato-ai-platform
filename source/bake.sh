#!/bin/bash
set -euo pipefail
export OMP_NUM_THREADS=2
cd "$(dirname "$0")"
dest=../apps/admin/public/tomato-motion
raw=../render
mkdir -p "$dest" "$raw"
one(){
 local action="$1" w="$2" h="$3" n="$4" f="$5" q="$6"
 echo "Generating $action" >&2
 ./animate "$action" "$w" "$h" "$n" 0 "$n" 2 > "$raw/$action.rgba"
 ffmpeg -hide_banner -loglevel error -y -f rawvideo -pix_fmt rgba -s "${w}x${h}" -r "$f" -i "$raw/$action.rgba" -an -vcodec libwebp_anim -q:v "$q" -compression_level 4 -loop 0 -pix_fmt yuva420p -threads 1 "$dest/$action.webp"
 ffmpeg -hide_banner -loglevel error -y -f rawvideo -pix_fmt rgba -s "${w}x${h}" -r "$f" -i "$raw/$action.rgba" -vf "select=eq(n\,0)" -frames:v 1 -vcodec libwebp -q:v 85 -threads 1 "$dest/$action-still.webp"
 du -h "$dest/$action.webp" >&2
}
runone(){
 case "$1" in
 gateway|login) one "$1" 816 704 120 30 74;;
 privacy) one "$1" 624 540 100 25 74;;
 playground|refund|success|thinking|error) one "$1" 484 418 100 25 74;;
 *) one "$1" 352 304 80 20 76;;
 esac
}
if [ "$#" -eq 0 ]; then
 set -- gateway login privacy playground refund thinking success error idle budget cache guardrails prompts evals traces teams routing
fi
for item in "$@"; do
 runone "$item" &
 if [ "$(jobs -rp | wc -l)" -ge 3 ]; then wait -n; fi
done
wait
