"""Validate Bunnycam's fixed-shape YOLO11 ONNX export without loading a checkpoint."""
import ast

MAX_ONNX_BYTES = 64 * 1024 * 1024
LABELS = ("aune", "dippi")
INPUT_SIZE = 640
END_TO_END_SHAPE = (1, 300, 6)
OUTPUT_SHAPE = (1, 6, 8400)


def validate_onnx(path):
    import onnx

    model = onnx.load_model_from_string(path.read_bytes())
    if model.functions or model.training_info:
        raise ValueError("Expected a standalone inference graph.")
    if any(item.domain not in ("", "ai.onnx") for item in model.opset_import):
        raise ValueError("Custom ONNX operators are unsupported.")

    # Walk nested protobuf fields so the check also sees tensors inside
    # operator attributes. The Pi needs all weights in the uploaded file.
    def inspect(message):
        if isinstance(message, onnx.TensorProto) and (
            message.external_data or message.data_location == onnx.TensorProto.EXTERNAL
        ):
            raise ValueError("ONNX weights must be embedded in the file.")
        for field, value in message.ListFields():
            if field.message_type is not None:
                for child in value if field.is_repeated else (value,):
                    inspect(child)

    inspect(model)
    if any(node.domain not in ("", "ai.onnx") or
           any(attr.type in (onnx.AttributeProto.GRAPH, onnx.AttributeProto.GRAPHS)
               for attr in node.attribute) for node in model.graph.node):
        raise ValueError("Expected a standard ONNX graph without control flow.")

    def shape(value):
        tensor = value.type.tensor_type
        if tensor.elem_type != onnx.TensorProto.FLOAT:
            raise ValueError("Expected a float32 model.")
        return tuple(dim.dim_value for dim in tensor.shape.dim)

    inputs, outputs = model.graph.input, model.graph.output
    if len(inputs) != 1 or shape(inputs[0]) != (1, 3, INPUT_SIZE, INPUT_SIZE):
        raise ValueError("Expected a fixed 640 × 640 Bunnycam export.")
    metadata = {item.key: item.value for item in model.metadata_props}
    end_to_end = metadata.get("end2end", "").lower() == "true"
    expected = END_TO_END_SHAPE if end_to_end else OUTPUT_SHAPE
    if len(outputs) != 1 or shape(outputs[0]) != expected:
        raise ValueError("Unsupported detection output layout.")
    # The detector indexes LABELS directly, so class order matters as much as names.
    names = metadata.get("names", "")
    labels = ast.literal_eval(names) if len(names) <= 128 and names else {}
    if not isinstance(labels, dict) or set(labels) != {0, 1} or tuple(
        str(labels[index]).casefold() for index in range(2)
    ) != LABELS:
        raise ValueError("Expected class 0 Aune and class 1 Dippi.")
    onnx.checker.check_model(model)
