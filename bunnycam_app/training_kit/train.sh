#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
python3 train.py --check-config
echo
echo "Bunnycam will create .venv here, install the training dependencies, and download the selected YOLO weights if needed."
echo "It will run training on this computer and put the results in model/."
echo "PyTorch and its dependencies can be a large download. No administrator access is needed."
read -r -p "Continue? [y/N] " answer
case "$answer" in
  y|Y|yes|YES) ;;
  *) exit 0 ;;
esac

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-training.txt
exec .venv/bin/python train.py
