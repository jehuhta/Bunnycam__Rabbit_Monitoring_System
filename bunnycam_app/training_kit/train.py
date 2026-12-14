"""Train a candidate locally from the dataset beside this file."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from config import training_config


ROOT = Path(__file__).resolve().parent


def read_config() -> dict:
    return training_config(json.loads((ROOT / "training-config.json").read_text(encoding="utf-8")))


def check_dataset() -> None:
    for split in ("train", "val"):
        if not any((ROOT / "images" / split).glob("*.jpg")):
            raise ValueError(f"The {split} split has no pictures. Export a reviewed dataset first.")
    if not any(label.read_text(encoding="utf-8").strip() for label in (ROOT / "labels" / "train").glob("*.txt")):
        raise ValueError("The training split has no rabbit boxes. Label more rabbit frames and export again.")


def train(config: dict) -> None:
    os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / ".venv" / "ultralytics-config"))
    os.environ.setdefault("YOLO_AUTOINSTALL", "false")
    import torch
    from ultralytics import YOLO, settings

    settings.update({"sync": False})
    options = dict(config)
    checkpoint = options.pop("model")
    requested_device = options.pop("device")
    has_cuda = torch.cuda.is_available()
    if requested_device == "cuda" and not has_cuda:
        raise ValueError("PyTorch cannot see an NVIDIA GPU. Select CPU or Automatic and export again.")
    device = 0 if has_cuda and requested_device in ("auto", "cuda") else "cpu"

    output = ROOT / "model"
    output.mkdir(exist_ok=True)
    # Use the known export layout and an absolute POSIX path, without modifying dataset.yaml.
    dataset = output / "dataset.local.yaml"
    dataset.write_text(
        f"path: {json.dumps(ROOT.as_posix(), ensure_ascii=False)}\n"
        "train: images/train\nval: images/val\nnames:\n  0: Aune\n  1: Dippi\n",
        encoding="utf-8",
    )
    model = YOLO(checkpoint)
    model.train(
        data=str(dataset), device=device, workers=0, project=str(output),
        name="candidate", exist_ok=False, **options,
    )
    run = Path(model.trainer.save_dir)
    best = Path(model.trainer.best)
    if not best.is_file():
        raise ValueError(f"No best checkpoint was produced. Check the training output in {run}.")
    candidate = run / "Model 0.02-Bunnycam_Candidate.pt"
    shutil.copyfile(best, candidate)
    (run / "training-config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    with (run / "installed-packages.txt").open("w", encoding="utf-8") as packages:
        subprocess.run([sys.executable, "-m", "pip", "freeze"], stdout=packages, check=False)
    print(f"\nCandidate checkpoint: {candidate}")
    print(f"Training and validation results: {run}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true", help="Validate and show the exported settings.")
    args = parser.parse_args()
    try:
        config = read_config()
        check_dataset()
        if args.check_config:
            print(json.dumps(config, indent=2))
        else:
            train(config)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Bunnycam training: {error}") from None


if __name__ == "__main__":
    main()
