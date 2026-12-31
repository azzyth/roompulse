#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXT_DIR="${ROOT_DIR}/external"
mkdir -p "${EXT_DIR}"

clone_if_missing() {
  local name="$1"
  local url="$2"
  local target="${EXT_DIR}/${name}"
  if [ -d "${target}/.git" ]; then
    echo "[skip] ${name} already cloned at ${target}"
  else
    echo "[clone] ${name} <- ${url}"
    git clone --depth 1 "${url}" "${target}"
  fi
}

clone_if_missing "aw-client" "https://github.com/ActivityWatch/aw-client.git"
clone_if_missing "VelvetVoice" "https://github.com/ysharma3501/VelvetVoice.git"
clone_if_missing "olmicro" "https://github.com/allenai/olmicro.git"
clone_if_missing "ggwave" "https://github.com/ggerganov/ggwave.git"

echo ""
echo "Done. Reference repos in ${EXT_DIR}:"
ls -1 "${EXT_DIR}"
