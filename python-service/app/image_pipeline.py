from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python
from mediapipe.tasks.python import vision


STRATEGIES = {"blur", "mosaic", "cover"}
PRIVACY_LEVELS = {"light", "standard", "strict"}
_DETECTOR_LOCK = Lock()


def _default_model_path() -> Path:
    if os.name == "nt":
        root = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache"))
    return root / "FacePrivacy" / "models" / "blaze_face_short_range.tflite"


@dataclass(frozen=True)
class FaceRegion:
    x: int
    y: int
    width: int
    height: int
    score: float


def decode_image(raw: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("uploaded file is not a supported image")
    return image


@lru_cache(maxsize=1)
def _face_detector() -> vision.FaceDetector:
    model_path = Path(os.getenv(
        "FACE_DETECTOR_MODEL",
        _default_model_path(),
    ))
    if not model_path.is_file():
        raise RuntimeError(
            "face detector model is missing; run scripts/download_models.ps1 first"
        )
    options = vision.FaceDetectorOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.IMAGE,
        min_detection_confidence=0.5,
    )
    return vision.FaceDetector.create_from_options(options)


def _detect_faces_once(image: np.ndarray) -> list[FaceRegion]:
    height, width = image.shape[:2]
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    with _DETECTOR_LOCK:
        result = _face_detector().detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))

    regions: list[FaceRegion] = []
    for detection in result.detections or []:
        box = detection.bounding_box
        x = max(0, box.origin_x)
        y = max(0, box.origin_y)
        right = min(width, box.origin_x + box.width)
        bottom = min(height, box.origin_y + box.height)
        if right > x and bottom > y:
            score = detection.categories[0].score if detection.categories else 0.0
            regions.append(FaceRegion(x, y, right - x, bottom - y, score))
    return regions


def merge_face_regions(regions: list[FaceRegion]) -> list[FaceRegion]:
    """Suppress overlapping detections from full-image and tile passes."""
    kept: list[FaceRegion] = []
    for candidate in sorted(regions, key=lambda face: face.score, reverse=True):
        duplicate = False
        for face in kept:
            intersection = max(0, min(face.x + face.width, candidate.x + candidate.width) - max(face.x, candidate.x)) * max(
                0, min(face.y + face.height, candidate.y + candidate.height) - max(face.y, candidate.y)
            )
            area_a, area_b = face.width * face.height, candidate.width * candidate.height
            iou = intersection / max(1, area_a + area_b - intersection)
            containment = intersection / max(1, min(area_a, area_b))
            if iou >= 0.35 or containment >= 0.8:
                duplicate = True
                break
        if not duplicate:
            kept.append(candidate)
    return sorted(kept, key=lambda face: (face.y, face.x))


def detect_faces(image: np.ndarray) -> list[FaceRegion]:
    regions = _detect_faces_once(image)
    height, width = image.shape[:2]
    scale = min(2.5, 1800 / max(height, width))
    if scale > 1.0:
        enlarged = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        regions.extend(FaceRegion(
            int(face.x / scale), int(face.y / scale),
            max(1, int(face.width / scale)), max(1, int(face.height / scale)), face.score,
        ) for face in _detect_faces_once(enlarged))
    # Always inspect overlapping tiles, even if a foreground face was already found.
    # Nine bounded passes increase the effective size of background faces.
    if min(height, width) >= 240:
        tile_w, tile_h = max(1, int(width * 0.6)), max(1, int(height * 0.6))
        for top in sorted({0, (height - tile_h) // 2, height - tile_h}):
            for left in sorted({0, (width - tile_w) // 2, width - tile_w}):
                tile = image[top:top + tile_h, left:left + tile_w]
                regions.extend(FaceRegion(
                    face.x + left, face.y + top, face.width, face.height, face.score,
                ) for face in _detect_faces_once(tile))
    # A second, smaller tile scale targets distant faces in group photographs.
    if min(height, width) >= 600:
        side = max(180, min(height, width) // 3)
        xs = sorted({round(i * (width - side) / 4) for i in range(5)})
        ys = sorted({round(i * (height - side) / 4) for i in range(5)})
        for top in ys:
            for left in xs:
                tile = image[top:top + side, left:left + side]
                regions.extend(FaceRegion(
                    face.x + left, face.y + top, face.width, face.height, face.score,
                ) for face in _detect_faces_once(tile) if face.score >= 0.65)
    # Complement short-range BlazeFace on medium frontal faces in wide scenes.
    import shutil
    cascade_path = _default_model_path().parent / 'haarcascade_frontalface_default.xml'
    if not cascade_path.exists():
        cascade_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(cv2.data.haarcascades) / 'haarcascade_frontalface_default.xml', cascade_path)
    cascade = cv2.CascadeClassifier(str(cascade_path))
    gray = cv2.equalizeHist(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
    for x, y, w, h in cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(24, 24)):
        regions.append(FaceRegion(int(x), int(y), int(w), int(h), .5))
    # Recheck candidate crops: large patterned clothing can trigger the short-range
    # model when presented as a whole scene. A centered crop is a second view,
    # not an independent accuracy guarantee.
    verified = []
    for face in merge_face_regions(regions):
        pad = int(max(face.width, face.height) * .3)
        left, top = max(0, face.x-pad), max(0, face.y-pad)
        crop = image[top:min(height, face.y+face.height+pad), left:min(width, face.x+face.width+pad)]
        if crop.size == 0:
            continue
        checks = _detect_faces_once(crop)
        if any(abs((candidate.x + candidate.width/2 + left) - (face.x + face.width/2)) < face.width*.45
               and abs((candidate.y + candidate.height/2 + top) - (face.y + face.height/2)) < face.height*.45
               for candidate in checks):
            verified.append(face)
    return verified


def _expanded(
    region: FaceRegion,
    image: np.ndarray,
    privacy_level: str,
) -> tuple[int, int, int, int]:
    height, width = image.shape[:2]
    padding = {
        "light": (0.08, 0.12),
        "standard": (0.12, 0.18),
        "strict": (0.20, 0.28),
    }[privacy_level]
    pad_x = int(region.width * padding[0])
    pad_y = int(region.height * padding[1])
    x1 = max(0, region.x - pad_x)
    y1 = max(0, region.y - pad_y)
    x2 = min(width, region.x + region.width + pad_x)
    y2 = min(height, region.y + region.height + pad_y)
    return x1, y1, x2, y2


def _blur(area: np.ndarray, level: str = 'standard') -> np.ndarray:
    sigma = max(6, min(area.shape[:2]) * {'light': .12, 'standard': .22, 'strict': .32}[level])
    return cv2.GaussianBlur(area, (0, 0), sigma)


def _mosaic(area: np.ndarray, level: str = 'standard') -> np.ndarray:
    block = max(8, min(area.shape[:2]) // {'light': 10, 'standard': 6, 'strict': 3}[level])
    small_w = max(1, area.shape[1] // block)
    small_h = max(1, area.shape[0] // block)
    small = cv2.resize(area, (small_w, small_h), interpolation=cv2.INTER_LINEAR)
    return cv2.resize(small, (area.shape[1], area.shape[0]), interpolation=cv2.INTER_NEAREST)


def apply_strategy(
    image: np.ndarray,
    faces: list[FaceRegion],
    strategy: str,
    privacy_level: str,
) -> np.ndarray:
    if strategy not in STRATEGIES:
        raise ValueError(f"unsupported strategy: {strategy}")
    if privacy_level not in PRIVACY_LEVELS:
        raise ValueError(f"unsupported privacy level: {privacy_level}")
    output = image.copy()
    for face in faces:
        x1, y1, x2, y2 = _expanded(face, output, privacy_level)
        area = output[y1:y2, x1:x2]
        if strategy == "blur":
            output[y1:y2, x1:x2] = _blur(area, privacy_level)
        elif strategy == "mosaic":
            output[y1:y2, x1:x2] = _mosaic(area, privacy_level)
        else:
            output[y1:y2, x1:x2] = (32, 32, 32)
    return output


def assess_quality(image: np.ndarray) -> dict:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())
    if sharpness < 80:
        level = "low"
    elif sharpness < 300:
        level = "medium"
    else:
        level = "high"
    return {
        "sharpness": round(sharpness, 2),
        "brightness": round(brightness, 2),
        "level": level,
    }


def ssim(image_a: np.ndarray, image_b: np.ndarray) -> float:
    gray_a = cv2.cvtColor(image_a, cv2.COLOR_BGR2GRAY).astype(np.float64)
    gray_b = cv2.cvtColor(image_b, cv2.COLOR_BGR2GRAY).astype(np.float64)
    mean_a = cv2.GaussianBlur(gray_a, (11, 11), 1.5)
    mean_b = cv2.GaussianBlur(gray_b, (11, 11), 1.5)
    variance_a = cv2.GaussianBlur(gray_a * gray_a, (11, 11), 1.5) - mean_a * mean_a
    variance_b = cv2.GaussianBlur(gray_b * gray_b, (11, 11), 1.5) - mean_b * mean_b
    covariance = cv2.GaussianBlur(gray_a * gray_b, (11, 11), 1.5) - mean_a * mean_b
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    score = ((2 * mean_a * mean_b + c1) * (2 * covariance + c2)) / (
        (mean_a * mean_a + mean_b * mean_b + c1)
        * (variance_a + variance_b + c2)
        + 1e-12
    )
    return float(np.clip(score.mean(), -1.0, 1.0))


def face_region_metrics(
    original: np.ndarray,
    processed: np.ndarray,
    faces: list[FaceRegion],
    privacy_level: str,
) -> dict:
    """Measure quality inside protected regions instead of only across the full image."""
    if not faces:
        return {"psnr": None, "ssim": None, "areaRatio": 0.0}

    mask = np.zeros(original.shape[:2], dtype=np.uint8)
    psnr_values: list[float] = []
    ssim_values: list[float] = []
    for face in faces:
        x1, y1, x2, y2 = _expanded(face, original, privacy_level)
        if x2 <= x1 or y2 <= y1:
            continue
        mask[y1:y2, x1:x2] = 255
        original_roi = original[y1:y2, x1:x2]
        processed_roi = processed[y1:y2, x1:x2]
        psnr_value = float(cv2.PSNR(original_roi, processed_roi))
        psnr_values.append(psnr_value if np.isfinite(psnr_value) else 99.0)
        ssim_values.append(ssim(original_roi, processed_roi))

    if not psnr_values:
        return {"psnr": None, "ssim": None, "areaRatio": 0.0}
    return {
        "psnr": round(float(np.mean(psnr_values)), 4),
        "ssim": round(float(np.mean(ssim_values)), 6),
        "areaRatio": round(float(cv2.countNonZero(mask) / mask.size), 4),
    }


def _build_result(
    original: np.ndarray,
    processed: np.ndarray,
    faces: list[FaceRegion],
    requested_strategy: str,
    selected_strategy: str,
    privacy_level: str,
    started: float,
    agent_trace: list[dict] | None = None,
) -> dict:
    faces_after = detect_faces(processed)
    suppression_rate = max(0.0, min(1.0, 1 - len(faces_after) / max(1, len(faces))))
    roi_metrics = face_region_metrics(original, processed, faces, privacy_level)
    ok, encoded = cv2.imencode(".jpg", processed, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise RuntimeError("failed to encode processed image")
    return {
        "requestedStrategy": requested_strategy,
        "strategy": selected_strategy,
        "privacyLevel": privacy_level,
        "faceCount": len(faces),
        "faces": [face.__dict__ for face in faces],
        "quality": assess_quality(original),
        "metrics": {
            "psnr": float(cv2.PSNR(original, processed)),
            "ssim": ssim(original, processed),
            "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
            "faceRoiPsnr": roi_metrics["psnr"],
            "faceRoiSsim": roi_metrics["ssim"],
            "faceAreaRatio": roi_metrics["areaRatio"],
        },
        "privacyEvaluation": {
            "detectedFacesBefore": len(faces),
            "detectedFacesAfter": len(faces_after),
            "detectionSuppressionRate": round(suppression_rate, 4),
            "isProxyMetric": True,
            "note": "基于固定人脸检测器的辅助指标，不等同于人脸识别准确率",
        },
        "agentTrace": agent_trace or [],
        "imageBase64": base64.b64encode(encoded.tobytes()).decode("ascii"),
    }


def process_image(raw: bytes, strategy: str, privacy_level: str, progress_callback=None) -> dict:
    started = time.perf_counter()
    if strategy == "auto":
        from .agent import process_with_agent

        return process_with_agent(raw, privacy_level, started, progress_callback)
    if strategy not in STRATEGIES:
        raise ValueError(f"unsupported strategy: {strategy}")
    if privacy_level not in PRIVACY_LEVELS:
        raise ValueError(f"unsupported privacy level: {privacy_level}")
    original = decode_image(raw)
    faces = detect_faces(original)
    if not faces:
        raise ValueError("no face detected")
    if progress_callback:
        progress_callback({"phase": "detect", "message": f"人脸检测完成，候选复核后保留 {len(faces)} 张"})
        progress_callback({"phase": "apply", "message": f"按{privacy_level}等级应用{strategy}策略"})
    processed = apply_strategy(original, faces, strategy, privacy_level)
    if progress_callback:
        progress_callback({"phase": "evaluate", "message": "脱敏完成，正在计算全图与人脸区域指标"})
    return _build_result(
        original,
        processed,
        faces,
        strategy,
        strategy,
        privacy_level,
        started,
    )
