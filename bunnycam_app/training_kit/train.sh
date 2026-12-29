#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )); then
  echo "Usage: bash train.sh [path-to-newly-extracted-kit]" >&2
  exit 2
fi

refresh=()
if (( $# == 1 )); then
  source_dir=$(realpath -- "$1")
  refresh=(--refresh-from "$source_dir")
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
# Check the selected kit before asking to replace files or installing packages.
python3 train.py --check-config "${refresh[@]}"
echo
if (( ${#refresh[@]} )); then
  echo "This will replace images/, labels/, dataset.yaml, and training-config.json using:"
  echo "  $source_dir"
  echo "Previous model results and any existing local environment will be kept."
fi
echo "Bunnycam will use .venv here, install the training dependencies, and download the selected YOLO weights if needed."
echo "It will run training on this computer and put the results in model/."
echo "PyTorch and its dependencies can be a large download. No administrator access is needed."
read -r -p "Continue? [y/N] " answer
case "$answer" in
  y|Y|yes|YES) ;;
  *) exit 0 ;;
esac

if [[ -L .venv ]]; then
  echo "Use a regular .venv directory inside the training folder." >&2
  exit 1
fi
if (( ${#refresh[@]} )); then
  python3 train.py "${refresh[@]}"
fi
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-training.txt
.venv/bin/python train.py

echo
if read -r -p "Delete the local .venv to free disk space? [y/N] " answer; then
  case "$answer" in
    y|Y|yes|YES)
      rm -rf -- .venv
      echo "Removed .venv. Your trained models and results are still in model/."
      ;;
  esac
fi
