#!/usr/bin/env bash
# One-command installer for macOS and Linux (on Windows, untested: try Git Bash or WSL2; see the README).
# Usage, from the repo folder:   bash install.sh
# On Linux, Docker may need sudo. Rather than running this script with sudo,
# add yourself to the docker group once: sudo usermod -aG docker $USER (then log out and in).
set -euo pipefail
cd "$(dirname "$0")"

ENV_NAME="${MONAI_ENV:-monai}"

step() { printf '\n==> %s\n' "$1"; }
fail() { printf '\nERROR: %s\n' "$1" >&2; exit 1; }

step "1/5 Checking Docker and conda"
command -v docker >/dev/null || fail "Docker is not installed. Get Docker Desktop: https://www.docker.com/products/docker-desktop/"
docker info >/dev/null 2>&1 || fail "Docker is installed but not running (open Docker Desktop), or on Linux needs sudo (see the top of this script)."
command -v conda >/dev/null || fail "conda is not installed. Get Miniconda: https://docs.conda.io/en/latest/miniconda.html"

step "2/5 Starting Orthanc (PACS)"
if docker ps -a --format '{{.Names}}' | grep -qx orthanc; then
  docker start orthanc >/dev/null
else
  docker compose up -d
fi

step "3/5 Python environment '$ENV_NAME' and packages"
eval "$(conda shell.bash hook)"
if conda env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
  echo "Environment '$ENV_NAME' already exists; reusing it."
else
  conda create -n "$ENV_NAME" -c conda-forge --override-channels python=3.11 -y
fi
conda activate "$ENV_NAME"
pip install -r requirements.txt

step "4/5 MONAI Label app"
if [ -d "$HOME/monai_apps/monaibundle" ]; then
  echo "Already downloaded."
else
  monailabel apps --download --name monaibundle --output "$HOME/monai_apps"
fi

step "5/5 Example data (5 PROSTATEx patients, about 200 MB)"
for i in $(seq 1 30); do
  curl -sf -u orthanc:orthanc http://localhost:8042/system >/dev/null && break
  sleep 2
done
python scripts/load_data.py

printf '\nInstallation complete. Start the platform with:\n\n  conda activate %s\n  python start.py\n\n' "$ENV_NAME"
