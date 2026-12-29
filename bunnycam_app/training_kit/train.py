"""Train a candidate locally from the dataset beside this file."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from config import training_config


ROOT = Path(__file__).resolve().parent


def read_config(root: Path) -> dict:
    return training_config(json.loads((root / "training-config.json").read_text(encoding="utf-8")))


def check_dataset(root: Path) -> None:
    if not (root / "dataset.yaml").is_file():
        raise ValueError("The training kit is missing dataset.yaml.")
    for split in ("train", "val"):
        if not any((root / "images" / split).glob("*.jpg")):
            raise ValueError(f"The {split} split has no pictures. Export a reviewed dataset first.")
    if not any(label.read_text(encoding="utf-8").strip() for label in (root / "labels" / "train").glob("*.txt")):
        raise ValueError("The training split has no rabbit boxes. Label more rabbit frames and export again.")


def refresh_dataset(source: Path) -> None:
    if source == ROOT or ROOT in source.parents or source in ROOT.parents:
        raise ValueError("Choose a newly extracted kit in a separate folder.")
    names = ("images", "labels", "dataset.yaml", "training-config.json")
    with TemporaryDirectory(prefix=".dataset-refresh-", dir=ROOT) as temp:
        stage = Path(temp)
        previous = stage / "previous"
        previous.mkdir()

        for name in names:
            item = source / name
            if item.is_symlink():
                raise ValueError(f"{name} must be a regular file or directory.")
            if name in ("images", "labels"):
                copied = stage / name
                shutil.copytree(item, copied, symlinks=True)
                if any(entry.is_symlink() for entry in copied.rglob("*")):
                    raise ValueError(f"{name} must not contain symbolic links.")
            else:
                shutil.copyfile(item, stage / name)
        read_config(stage)
        check_dataset(stage)

        # Validate the staged copy before moving any live data. Track both sets
        # of renames so a partial refresh can restore the previous kit.
        backed_up = []
        installed = []
        try:
            for name in names:
                target = ROOT / name
                if target.exists() or target.is_symlink():
                    target.rename(previous / name)
                    backed_up.append(name)
                (stage / name).rename(target)
                installed.append(name)
        except (OSError, KeyboardInterrupt):
            for name in reversed(installed):
                (ROOT / name).rename(stage / name)
            for name in reversed(backed_up):
                (previous / name).rename(ROOT / name)
            raise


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
    # The Pi expects one fixed-size image per inference, independent of the
    # training image size. Its detector handles suppression for raw outputs.
    exported = YOLO(str(candidate)).export(
        format="onnx", imgsz=640, batch=1, dynamic=False, simplify=False, nms=False, opset=17,
    )
    print(f"Upload this model in Bunnycam Settings: {exported}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true", help="Validate and show the exported settings.")
    parser.add_argument("--refresh-from", type=Path, help="Replace the dataset and config from an extracted kit.")
    args = parser.parse_args()
    try:
        source = args.refresh_from.resolve() if args.refresh_from else ROOT
        config = read_config(source)
        check_dataset(source)
        if args.check_config:
            print(json.dumps(config, indent=2))
        elif args.refresh_from:
            refresh_dataset(source)
            print("Dataset and training config updated.")
        else:
            train(config)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Bunnycam training: {error}") from None


if __name__ == "__main__":
    main()
