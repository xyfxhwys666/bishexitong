"""Offline paired experiments. Run from python-service: python -m app.experiments --help."""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .image_pipeline import (
    _build_result, _default_model_path, apply_strategy, decode_image, detect_faces,
)
import os

METRICS = ('psnr', 'ssim', 'faceRoiPsnr', 'faceRoiSsim', 'faceAreaRatio', 'elapsedMs')
FIELDS = ('image', 'sha256', 'group', 'strategy', 'privacyLevel', 'repeat', 'status',
          'faceCount', 'detectionMs', *METRICS, 'error')


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row['group'], row['strategy'], row['privacyLevel']), []).append(row)
    result = []
    for (group, strategy, level), samples in sorted(groups.items()):
        valid = [row for row in samples if row['status'] == 'COMPLETED']
        summary = dict(group=group, strategy=strategy, privacyLevel=level,
                       attempts=len(samples), completed=len(valid), failed=len(samples) - len(valid))
        for metric in METRICS:
            values = [row[metric] for row in valid if row.get(metric) is not None]
            summary[f'{metric}_mean'] = statistics.mean(values) if values else None
            summary[f'{metric}_std'] = statistics.stdev(values) if len(values) > 1 else (0 if values else None)
            summary[f'{metric}_median'] = statistics.median(values) if values else None
        result.append(summary)
    return result


def write_csv(path: Path, rows: list[dict], fields) -> None:
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def run(manifest: Path, output: Path, levels: list[str], repeats: int) -> dict:
    # A new directory prevents accidentally replacing an earlier experiment.
    output.mkdir(parents=True, exist_ok=False)
    with manifest.open(encoding='utf-8-sig', newline='') as stream:
        inputs = list(csv.DictReader(stream))
    if not inputs or any(not item.get('path') for item in inputs):
        raise ValueError('manifest must contain path,group columns and at least one image')
    rows, regions = [], []
    for item in inputs:
        image_path = (manifest.parent / item['path']).resolve()
        base = dict(image=item['path'], group=item.get('group') or 'unspecified', sha256='')
        detection_started = time.perf_counter()
        try:
            raw = image_path.read_bytes()
            base['sha256'] = hashlib.sha256(raw).hexdigest()
            original = decode_image(raw)
            faces = detect_faces(original)
            if not faces:
                raise ValueError('no face detected; manual review required')
            detection_ms = (time.perf_counter() - detection_started) * 1000
            regions.append(dict(**base, faces=[face.__dict__ for face in faces]))
        except Exception as exc:
            for level in levels:
                for strategy in ('blur', 'mosaic', 'cover'):
                    for repeat in range(1, repeats + 1):
                        rows.append(dict(**base, strategy=strategy, privacyLevel=level,
                                         repeat=repeat, status='FAILED', error=str(exc)))
            continue
        for level in levels:
            for strategy in ('blur', 'mosaic', 'cover'):
                for repeat in range(1, repeats + 1):
                    row = dict(**base, strategy=strategy, privacyLevel=level, repeat=repeat,
                               faceCount=len(faces), detectionMs=detection_ms)
                    try:
                        started = time.perf_counter()
                        processed = apply_strategy(original, faces, strategy, level)
                        result = _build_result(original, processed, faces, strategy, strategy, level, started)
                        row.update(result['metrics'], status='COMPLETED', error='')
                    except Exception as exc:
                        row.update(status='FAILED', error=str(exc))
                    rows.append(row)
    write_csv(output / 'results.csv', rows, FIELDS)
    summaries = summarize(rows)
    write_csv(output / 'summary.csv', summaries, summaries[0].keys())
    (output / 'regions.json').write_text(json.dumps(regions, ensure_ascii=False, indent=2), encoding='utf-8')
    model = Path(os.getenv('FACE_DETECTOR_MODEL', _default_model_path()))
    config = dict(createdAt=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
                  packages={name: importlib.metadata.version(name) for name in
                            ('numpy', 'mediapipe', 'opencv-python-headless')},
                  manifestSha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                  modelSha256=hashlib.sha256(model.read_bytes()).hexdigest() if model.is_file() else None,
                  levels=levels, repeats=repeats, imageCount=len(inputs),
                  timing='elapsedMs excludes shared detection, includes processing and evaluation; detectionMs includes decoding and first model load',
                  aggregation='image-level repeats; std includes between-image and repeat variability, not a confidence interval',
                  privacy='no raw images or biometric embeddings exported; paths and face boxes are metadata')
    (output / 'config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(images=len(inputs), attempts=len(rows), completed=sum(row['status'] == 'COMPLETED' for row in rows))


def main():
    parser = argparse.ArgumentParser(description='Paired three-strategy image experiments with shared detection boxes')
    parser.add_argument('--manifest', type=Path, required=True, help='CSV with path,group columns; paths relative to CSV')
    parser.add_argument('--output', type=Path, required=True, help='New output directory')
    parser.add_argument('--levels', nargs='+', choices=['light', 'standard', 'strict'], default=['standard'])
    parser.add_argument('--repeats', type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10:
        parser.error('repeats must be between 1 and 10')
    print(json.dumps(run(args.manifest, args.output, args.levels, args.repeats), ensure_ascii=False))


if __name__ == '__main__':
    main()
