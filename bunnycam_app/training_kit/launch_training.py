"""Set up and run the Bunnycam Windows training kit without a shell script."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys

from train import ROOT, check_dataset, read_config, refresh_dataset


TORCH_INDEX = "https://download.pytorch.org/whl"


def confirm(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in {"y", "yes"}
    except EOFError:
        return False


def run(*arguments: str) -> None:
    subprocess.run(arguments, cwd=ROOT, check=True)


def check_environment_path(environment: Path) -> None:
    try:
        # Check the directory itself because cleanup may later remove the entire
        # environment. Windows junctions and symlinks are reparse points.
        path_info = environment.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(path_info.st_mode) or (
        path_info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Use a regular .venv folder inside this training workspace.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_kit", nargs="?", type=Path, help="A newly extracted kit to import.")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise SystemExit("This launcher is for 64-bit Windows on Intel or AMD. Use the Linux kit on Linux.")
    if not (3, 10) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit("Run the launcher with 64-bit Python 3.10–3.13, for example py -3.12 launch_training.py.")

    source = args.new_kit.resolve() if args.new_kit else ROOT
    environment = ROOT / ".venv"
    try:
        check_environment_path(environment)
        config = read_config(source)
        check_dataset(source)
        variant = "cu128" if config["device"] == "cuda" else "cpu"
        print(json.dumps(config, indent=2))
        if args.new_kit:
            print(f"Replace the dataset and training config here with the kit from:\n  {source}")
        print(f"Use .venv in this folder and install PyTorch ({variant}) and the pinned training dependencies.")
        print("The installer may download large packages. Model results will be saved under model/.")
        if not confirm("Continue? [y/N] "):
            return

        if args.new_kit:
            refresh_dataset(source)
        python = environment / "Scripts" / "python.exe"
        if not python.is_file():
            run(sys.executable, "-m", "venv", str(environment))
        run(str(python), "-m", "pip", "install", "--disable-pip-version-check", "--index-url",
            f"{TORCH_INDEX}/{variant}", f"torch==2.10.0+{variant}", f"torchvision==0.25.0+{variant}")
        run(str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements-training.txt")
        run(str(python), "train.py")
        if confirm("Delete the local .venv to free disk space? [y/N] "):
            check_environment_path(environment)
            shutil.rmtree(environment)
            print("Removed .venv. Your candidate models and results are still in model/.")
    except subprocess.CalledProcessError:
        raise SystemExit("Training setup or execution failed. See the output above for the cause.") from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"Bunnycam training: {error}") from None


if __name__ == "__main__":
    main()
