"""Lightweight visual understanding: scene fingerprints + face embeddings.

* Scene fingerprint: colour/light palette + rough layout of the frame. Cheap, no AI model.
* Faces: YuNet detector (OpenCV) + SFace recogniser (Apache-2.0). Small models,
  fast on CPU, faster on NVIDIA / Apple chips via ONNX Runtime.
"""
from __future__ import annotations

import hashlib
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .config import find_model, models_dir

DETECTOR_FILE = "face_detection_yunet.onnx"

# Face recognition models. Only downloaded once, verified by checksum.
FACE_MODELS = {
    "sface": {
        "file": "face_recognition_sface_2021dec.onnx",
        "url": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        "scale": 1.0, "mean": 0.0, "threshold": 0.42, "size_mb": 37,
    },
    "auraface": {
        "file": "auraface_r100.onnx",
        "url": "https://github.com/yakhyo/auraface-onnx/releases/download/weights/auraface_r100.onnx",
        "sha256": None,
        "scale": 1 / 127.5, "mean": 127.5, "threshold": 0.40, "size_mb": 250,
    },
}

# Standard 5-point face template (eyes, nose, mouth corners) for 112x112 crops.
ARC_TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float32,
)


# ---------------------------------------------------------------- model files

def model_path(name: str) -> Path:
    return find_model(FACE_MODELS[name]["file"])


def have_face_model(name: str) -> bool:
    return model_path(name).is_file() and find_model(DETECTOR_FILE).is_file()


def download_face_model(name: str, progress=None) -> Path:
    spec = FACE_MODELS[name]
    if model_path(name).is_file():
        return model_path(name)
    dest = models_dir() / spec["file"]
    tmp = dest.with_suffix(".part")
    if progress:
        progress(f"Downloading face model ({spec['size_mb']} MB, one time only)…")
    req = urllib.request.Request(spec["url"], headers={"User-Agent": "FootageSorter"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            f.write(chunk)
    if spec["sha256"] and h.hexdigest() != spec["sha256"]:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Face model download was corrupted (checksum mismatch). Please try again.")
    if tmp.stat().st_size < 1_000_000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Face model download failed (file too small).")
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------- scene fingerprint

SCENE_DIM = 16 * 4 * 4 + 4 * 4 * 3


def scene_vector(img) -> np.ndarray:
    """Palette (HSV histogram) + coarse 4x4 Lab layout, L2-normalised."""
    h, w = img.shape[:2]
    if w > 320:
        img = cv2.resize(img, (320, max(1, int(h * 320 / w))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [16, 4, 4], [0, 180, 0, 256, 0, 256]).flatten()
    hist = np.sqrt(hist / max(hist.sum(), 1.0))           # Hellinger: robust to exposure spikes
    lab = cv2.cvtColor(cv2.resize(img, (4, 4), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
    layout = (lab.astype(np.float32).reshape(-1) - 128.0) / 128.0
    layout = layout / (np.linalg.norm(layout) + 1e-6)
    v = np.concatenate([hist / (np.linalg.norm(hist) + 1e-6) * 0.8, layout * 0.45]).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-6)


# ---------------------------------------------------------------- faces

@dataclass
class Face:
    embedding: np.ndarray
    score: float
    size: int
    crop: np.ndarray  # small face image for naming people in the UI / catalogue


class FaceAnalyzer:
    def __init__(self, model_name: str = "sface", providers=None, min_face: int = 32, score: float = 0.75):
        self.spec = FACE_MODELS[model_name]
        self.min_face = min_face
        self.detector = cv2.FaceDetectorYN.create(str(find_model(DETECTOR_FILE)), "", (320, 320), score, 0.3, 200)
        self._lock = threading.Lock()
        self.session = None
        self.net = None
        providers = providers or ["CPUExecutionProvider"]
        try:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            if "DmlExecutionProvider" in providers:  # Windows GPU via DirectML
                opts.enable_mem_pattern = False
                opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            self.session = ort.InferenceSession(str(model_path(model_name)), opts, providers=providers)
            self.input_name = self.session.get_inputs()[0].name
            self.providers = self.session.get_providers()
        except Exception:
            self.net = cv2.dnn.readNet(str(model_path(model_name)))
            self.providers = ["OpenCV-CPU"]

    def detect(self, img):
        h, w = img.shape[:2]
        with self._lock:  # detector object is not thread-safe
            self.detector.setInputSize((w, h))
            _, faces = self.detector.detect(img)
        return [] if faces is None else faces

    def align(self, img, f) -> np.ndarray:
        pts = f[4:14].reshape(5, 2).astype(np.float32)
        m, _ = cv2.estimateAffinePartial2D(pts, ARC_TEMPLATE, method=cv2.LMEDS)
        return cv2.warpAffine(img, m, (112, 112), borderValue=0)

    def embed(self, crops: list) -> np.ndarray:
        if not crops:
            return np.zeros((0, 1), np.float32)
        blob = cv2.dnn.blobFromImages(crops, scalefactor=self.spec["scale"], size=(112, 112),
                                      mean=(self.spec["mean"],) * 3, swapRB=True, crop=False)
        if self.session is not None:
            if self.providers[0] == "CPUExecutionProvider":
                out = self.session.run(None, {self.input_name: blob.astype(np.float32)})[0]
            else:
                with self._lock:  # one GPU call at a time
                    out = self.session.run(None, {self.input_name: blob.astype(np.float32)})[0]
        else:
            with self._lock:
                self.net.setInput(blob)
                out = self.net.forward()
        out = out.reshape(len(crops), -1).astype(np.float32)
        return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-6)

    def faces(self, img) -> list[Face]:
        found = []
        for f in self.detect(img):
            x, y, w, h = f[:4]
            size = int(min(w, h))
            if size < self.min_face:
                continue
            # skip strong profiles: eyes too close together relative to face width
            eye_dist = float(np.hypot(*(f[4:6] - f[6:8])))
            if eye_dist < 0.28 * w:
                continue
            found.append(f)
        if not found:
            return []
        crops = [self.align(img, f) for f in found]
        embs = self.embed(crops)
        out = []
        H, W = img.shape[:2]
        for f, e in zip(found, embs):
            x, y, w, h = [int(v) for v in f[:4]]
            pad = int(0.35 * max(w, h))
            thumb = img[max(0, y - pad):min(H, y + h + pad), max(0, x - pad):min(W, x + w + pad)]
            if thumb.size:
                thumb = cv2.resize(thumb, (96, int(96 * thumb.shape[0] / max(thumb.shape[1], 1))))
            out.append(Face(embedding=e, score=float(f[14]), size=int(min(w, h)), crop=thumb))
        return out
