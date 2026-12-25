"""Peak person and car scores from the three pinned model exports.

OpenCV nets have mutable input buffers. Use one inference worker per process.
"""

from functools import cache
from pathlib import Path

import cv2 as cv
import numpy as np
import onnx
import onnxruntime as rt


def _blob(frame, width, height):
    """Letterbox with the YOLO training pad color, preserving aspect ratio."""
    h, w = frame.shape[:2]
    ratio = min(width / w, height / h)
    w, h = round(w * ratio), round(h * ratio)
    y, x = (height - h) // 2, (width - w) // 2
    pad = np.full((height, width, 3), 114, np.uint8)
    pad[y : y + h, x : x + w] = cv.resize(frame, (w, h))
    return cv.dnn.blobFromImage(pad, 1 / 255, swapRB=True)


@cache
def _nano(models: Path):
    return cv.dnn.readNetFromONNX(str(models / "yolov5n.onnx"))


def nano(models, frame):
    net = _nano(models)
    net.setInput(_blob(frame, 640, 640))
    rows = net.forward()[0]
    if rows.shape != (25200, 85):
        raise ValueError("Unexpected YOLOv5 output")
    # Objectness times COCO class probabilities (0 person, 2 car).
    return (rows[:, 4:5] * rows[:, [5, 7]]).max(axis=0)


@cache
def _ssd(models: Path):
    return cv.dnn.readNet(
        str(models / "ssd.caffemodel"), str(models / "deploy.prototxt")
    )


def ssd(models, frame):
    net = _ssd(models)
    net.setInput(cv.dnn.blobFromImage(frame, 1 / 127.5, (300, 300), (127.5,) * 3))
    rows = net.forward()[0, 0]
    # This export uses Pascal VOC class IDs.
    return [rows[rows[:, 1] == label, 2].max(initial=0) for label in (15, 7)]


def _resize_attention(graph, rows, cols):
    """The 640px export hardcodes a 20x20 attention grid at stride 32."""
    for tensor in graph.initializer:
        if "/attn/Constant" not in tensor.name or list(tensor.dims) != [4]:
            continue
        shape = onnx.numpy_helper.to_array(tensor).copy()
        if shape[-1] == 400:
            shape[-1] = rows * cols
        elif tuple(shape[-2:]) == (20, 20):
            shape[-2:] = [rows, cols]
        else:
            continue
        tensor.CopyFrom(onnx.numpy_helper.from_array(shape, tensor.name))


@cache
def _small(models: Path, height: int):
    # Presence needs only class scores. Drop box regression and NMS.
    source = onnx.load(str(models / "yolo26s.onnx"))
    model = onnx.utils.Extractor(source).extract_model(
        ["images"], ["/model.23/Sigmoid_output_0"]
    )
    graph = model.graph
    dims = graph.input[0].type.tensor_type.shape.dim
    dims[2].dim_value, dims[3].dim_value = height, 320
    del graph.value_info[:]
    # Strides 8, 16 and 32 yield 16 + 4 + 1 locations per 32px square.
    graph.output[0].type.tensor_type.shape.dim[2].dim_value = 21 * (height // 32) * 10
    _resize_attention(graph, height // 32, 10)
    onnx.checker.check_model(model)
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.log_severity_level = 3
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return rt.InferenceSession(
        model.SerializeToString(), opts, providers=["CPUExecutionProvider"]
    )


def small(models, frame, height):
    session = _small(models, height)
    scores = session.run(None, {"images": _blob(frame, 320, height)})[0]
    if scores.shape != (1, 80, 21 * (height // 32) * 10):
        raise ValueError("Unexpected YOLO26 output")
    return scores[0, [0, 2]].max(axis=1)
