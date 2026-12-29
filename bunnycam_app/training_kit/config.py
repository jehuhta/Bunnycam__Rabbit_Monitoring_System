"""Shared schema for the web form and offline training runner."""
from dataclasses import dataclass
import math


MODELS = {
    "yolo11n.pt": "YOLO11 Nano",
    "yolo11s.pt": "YOLO11 Small",
    "yolo11m.pt": "YOLO11 Medium",
    "yolo26n.pt": "YOLO26 Nano",
    "yolo26s.pt": "YOLO26 Small",
    "yolo26m.pt": "YOLO26 Medium",
}


@dataclass(frozen=True)
class NumberOption:
    label: str
    default: int | float
    minimum: int | float
    maximum: int | float
    step: int | float | str


NUMBERS = {
    "epochs": NumberOption("Epochs", 30, 1, 1000, 1),
    "imgsz": NumberOption("Image size (px)", 640, 320, 1280, 32),
    "batch": NumberOption("Batch size", 8, 1, 128, 1),
    "patience": NumberOption("Early stopping patience", 20, 0, 1000, 1),
    "lr0": NumberOption("Initial learning rate", 0.001, 0.000001, 1.0, "any"),
    "lrf": NumberOption("Final learning rate fraction", 0.01, 0.000001, 1.0, "any"),
    "momentum": NumberOption("Momentum", 0.937, 0.0, 0.999, "any"),
    "weight_decay": NumberOption("Weight decay", 0.0005, 0.0, 1.0, "any"),
    "mosaic": NumberOption("Mosaic probability", 1.0, 0.0, 1.0, "any"),
    "fliplr": NumberOption("Horizontal flip probability", 0.5, 0.0, 1.0, "any"),
}
OPTIMIZERS = ("AdamW", "SGD", "auto")
DEVICES = {"auto": "Automatic", "cpu": "CPU", "cuda": "NVIDIA GPU"}


def training_config(values: dict) -> dict:
    if not isinstance(values, dict):
        raise ValueError("Training settings must be an object.")
    unknown = set(values) - {*NUMBERS, "model", "optimizer", "device"}
    if unknown:
        raise ValueError(f"Unknown training setting: {', '.join(sorted(unknown))}.")
    config = {}
    for key, options in (("model", MODELS), ("optimizer", OPTIMIZERS), ("device", DEVICES)):
        value = values.get(key, next(iter(options)))
        if not isinstance(value, str) or value not in options:
            raise ValueError(f"Choose a supported {key}.")
        config[key] = value

    for key, field in NUMBERS.items():
        raw = values.get(key, field.default)
        if type(raw) not in (str, int, float):
            raise ValueError(f"{field.label} must be a number.")
        # The form sends strings and the kit stores JSON numbers. Use the default
        # to determine the expected type and reject fractional integer options.
        cast = type(field.default)
        if cast is int and isinstance(raw, float):
            raise ValueError(f"{field.label} must be a whole number.")
        try:
            value = cast(raw)
        except (ValueError, OverflowError):
            raise ValueError(f"{field.label} must be a valid number.") from None
        if not math.isfinite(value) or not field.minimum <= value <= field.maximum:
            raise ValueError(f"{field.label} must be between {field.minimum} and {field.maximum}.")
        config[key] = value

    if config["imgsz"] % 32:
        raise ValueError("Image size must be a multiple of 32.")
    return config
