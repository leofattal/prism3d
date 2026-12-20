#!/usr/bin/env bash
# Render the stereo pair in a Linux container (works on Intel and Apple-silicon Macs, Linux and WSL)
# and write dragon_2x1.jpg + dragon_L.jpg into the repo root for the page.
#
#   ./render/render.sh                 # full quality: 1280x960 per eye, 128 spp (~20 min on 2 CPU cores)
#   ./render/render.sh --quick         # 320x240, 16 spp test (~10 s)
#   ./render/render.sh -- --baseline 0.06   # extra arguments go to render_stereo.py
#
# Uses docker, or nerdctl (Rancher Desktop with containerd): set ENGINE to override.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)

ENGINE=${ENGINE:-$(command -v docker >/dev/null && docker info >/dev/null 2>&1 && echo docker || echo nerdctl)}
IMAGE=prism3d-render
MODEL_URL=https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/DragonAttenuation/glTF-Binary/DragonAttenuation.glb

SIZE=(--eye-width 1280 --height 960 --spp 128)
EXTRA=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --quick) SIZE=(--eye-width 320 --height 240 --spp 16); shift ;;
    --) shift; EXTRA=("$@"); break ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

mkdir -p render/assets render/out
[[ -f render/assets/DragonAttenuation.glb ]] || curl -fSL -o render/assets/DragonAttenuation.glb "$MODEL_URL"

# PrismRT publishes x86_64 Linux wheels, so the image is always linux/amd64
# (on Apple silicon it runs under emulation; there, `pip install prismrt` natively also works).
"$ENGINE" build --platform linux/amd64 -t "$IMAGE" render

"$ENGINE" run --rm --platform linux/amd64 -v "$ROOT":/work -w /work/render "$IMAGE" \
  python render_stereo.py assets/DragonAttenuation.glb --dolly 0.72 --baseline 0.045 \
  "${SIZE[@]}" --out out/dragon_2x1 --jpg-dir /work ${EXTRA[@]+"${EXTRA[@]}"}
