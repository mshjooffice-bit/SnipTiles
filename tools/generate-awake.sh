#!/bin/sh
# Optional build recipe for the locally generated keep-awake clip.
set -eu
cd "$(dirname "$0")/.."
ffmpeg -hide_banner -v error -nostdin -n \
    -f lavfi -i "color=c=0x18312f:s=96x54:r=2,drawgrid=w=12:h=54:t=2:c=0x245146" \
    -f lavfi -i 'anullsrc=r=16000:cl=mono' -t 900 -threads 1 \
    -c:v libx264 -pix_fmt yuv420p -profile:v baseline -crf 28 \
    -c:a aac -b:a 16k -movflags +faststart "${1:-sniptiles/web/awake.mp4}"
