"""Run Bunnycam ONNX exports using the CPU provider."""
import cv2
import numpy as np
from PIL import Image

from onnx_model import END_TO_END_SHAPE, INPUT_SIZE, LABELS, MAX_ONNX_BYTES, OUTPUT_SHAPE


class OnnxDetector:
    def __init__(self, path):
        import onnxruntime as ort

        with path.open("rb") as file:
            model = file.read(MAX_ONNX_BYTES + 1)
        if len(model) > MAX_ONNX_BYTES:
            raise ValueError("ONNX model exceeds the size limit.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    def detect(self, path, confidence, max_detections):
        with Image.open(path) as image:
            rgb = np.asarray(image.convert("RGB"))
        height, width = rgb.shape[:2]
        # Fit the image inside the square input without stretching it. Keep the
        # scale and padding offsets to map detections back to the original frame.
        scale = INPUT_SIZE / max(height, width)
        resized_width, resized_height = round(width * scale), round(height * scale)
        left = round((INPUT_SIZE - resized_width) / 2 - 0.1)
        top = round((INPUT_SIZE - resized_height) / 2 - 0.1)
        canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), 114, dtype=np.uint8)
        canvas[top:top + resized_height, left:left + resized_width] = cv2.resize(
            rgb, (resized_width, resized_height), interpolation=cv2.INTER_LINEAR
        )
        # Convert RGB pixels from height × width × channels to one batch of
        # channel-first float32 values in the range 0–1.
        tensor = np.ascontiguousarray(canvas.transpose(2, 0, 1)[None], dtype=np.float32) / 255
        output, = self.session.run(None, {self.input_name: tensor})
        # End-to-end exports give corner coordinates, a score and a class ID.
        # Raw exports give center coordinates, size and one score per class.
        end_to_end = output.shape == END_TO_END_SHAPE
        if end_to_end:
            rows = output[0]
            labels = rows[:, 5]
            scores = rows[:, 4]
        elif output.shape == OUTPUT_SHAPE:
            rows = output[0].T
            labels = rows[:, 4:].argmax(axis=1)
            scores = rows[:, 4:].max(axis=1)
        else:
            raise ValueError("Unexpected ONNX detection output shape.")
        candidates = []
        for label, rabbit in enumerate(LABELS):
            mask = (labels == label) & (scores >= confidence) & (scores <= 1)
            mask &= np.isfinite(rows).all(axis=1) & (rows[:, 2:4] > 0).all(axis=1)
            boxes = rows[mask, :4].copy()
            box_scores = scores[mask]
            if not len(boxes):
                continue
            if end_to_end:
                # Convert the bottom-right corner to width and height for the common output path.
                boxes[:, 2:] -= boxes[:, :2]
                kept = range(len(boxes))
            else:
                boxes[:, :2] -= boxes[:, 2:] / 2
                # Suppress overlapping raw predictions within one class so boxes for
                # different rabbits can overlap. End-to-end exports already select boxes.
                kept = cv2.dnn.NMSBoxes(boxes.tolist(), box_scores.tolist(), confidence, 0.7)
            for index in np.asarray(kept, dtype=int).ravel():
                x, y, w, h = boxes[index]
                # Remove padding, undo scaling and clip boxes to the visible image.
                # The API expects normalized left, top, right and bottom coordinates.
                bounds = np.clip(
                    [(x - left) / (scale * width), (y - top) / (scale * height),
                     (x + w - left) / (scale * width), (y + h - top) / (scale * height)], 0, 1,
                ).tolist()
                if bounds[0] < bounds[2] and bounds[1] < bounds[3]:
                    candidates.append({"rabbit": rabbit, "confidence": float(box_scores[index]), "bounds": bounds})
        candidates.sort(key=lambda candidate: candidate["confidence"], reverse=True)
        return candidates[:max_detections], (height, width)
