from __future__ import annotations

import os

from .image_pipeline import (
    PRIVACY_LEVELS,
    _build_result,
    apply_strategy,
    assess_quality,
    decode_image,
    detect_faces,
)


def _choose_strategy(face_count: int, quality_level: str, privacy_level: str) -> tuple[str, str]:
    if privacy_level == "strict":
        return "cover", "strict privacy level requires full local replacement"
    if quality_level == "low":
        return "cover", "low image quality makes reversible-looking blur less reliable"
    if face_count >= 3:
        return "mosaic", "multiple faces need a balanced local obfuscation strategy"
    if privacy_level == "light":
        return "blur", "light privacy level allows a visually smoother strategy"
    return "mosaic", "standard privacy level uses a balanced pixelation strategy"


def process_with_agent(raw: bytes, privacy_level: str, started: float, progress_callback=None) -> dict:
    if privacy_level not in PRIVACY_LEVELS:
        raise ValueError(f"unsupported privacy level: {privacy_level}")

    trace: list[dict] = []
    original = decode_image(raw)
    faces = detect_faces(original)
    if not faces:
        raise ValueError("no face detected")
    if progress_callback:
        progress_callback({"phase": "detect", "message": f"多尺度检测完成，复核后保留 {len(faces)} 张人脸候选"})
    trace.append({
        "step": 1,
        "thought": "I need the protected regions before selecting a strategy.",
        "action": "detect_faces",
        "observation": {"faceCount": len(faces)},
    })

    quality = assess_quality(original)
    if progress_callback:
        progress_callback({"phase": "assess", "message": f"质量统计完成：{quality['level']}，正在选择工具调用路径"})
    trace.append({
        "step": 2,
        "thought": "I will inspect image quality because aggressive processing is safer for poor-quality input.",
        "action": "assess_quality",
        "observation": quality,
    })

    selected, reason = _choose_strategy(len(faces), quality["level"], privacy_level)
    if os.getenv('AGENT_MODE', 'rules') == 'langchain':
        try:
            from .model_agent import run_model_agent
            if progress_callback:
                progress_callback({"phase": "model", "message": "正在向模型发送场景统计并等待工具调用结果；图片本身留在本机"})
            selected, processed, tool_trace = run_model_agent(original, faces, quality, privacy_level, progress_callback)
            trace.extend(tool_trace)
            for index, step in enumerate(trace, 1):
                step['step'] = index
            trace.append(dict(step=len(trace) + 1, action='agent_runtime',
                              thought='实际执行模式', observation={'mode': 'langchain', 'fallback': False}))
            return _build_result(original, processed, faces, 'auto', selected, privacy_level, started, trace)
        except Exception as exc:
            # Do not include remote errors, URLs, or credentials in persisted traces.
            trace.append(dict(step=len(trace) + 1, action='agent_runtime', thought='模型调用失败，执行规则兜底',
                              observation={'mode': 'rules', 'fallback': True, 'errorType': type(exc).__name__}))
    else:
        trace.append(dict(step=len(trace) + 1, action='agent_runtime', thought='实际执行模式',
                          observation={'mode': 'rules', 'fallback': False}))
    trace.append({
        "step": 3,
        "thought": "I will choose one strategy from the fixed policy set.",
        "action": "choose_strategy",
        "observation": {"strategy": selected, "reason": reason},
    })

    processed = apply_strategy(original, faces, selected, privacy_level)
    if progress_callback:
        progress_callback({"phase": "apply", "message": f"规则选择{selected}策略，正在处理 {len(faces)} 张人脸候选"})
    trace.append({
        "step": 4,
        "thought": "I will apply the selected strategy only to detected face regions.",
        "action": "apply_strategy",
        "observation": {"strategy": selected, "faceCount": len(faces)},
    })
    result = _build_result(
        original,
        processed,
        faces,
        "auto",
        selected,
        privacy_level,
        started,
        trace,
    )
    if progress_callback:
        progress_callback({"phase": "evaluate", "message": "脱敏完成，正在计算质量与辅助隐私指标"})
    trace.append({
        "step": 5,
        "thought": "I will evaluate the output before returning it.",
        "action": "evaluate_metrics",
        "observation": result["metrics"],
    })
    for index, step in enumerate(trace, 1):
        step['step'] = index
    return result
