"""Safely import a local ZIP into an ignored, normalized experiment dataset."""
import argparse
import csv
import hashlib
import json
import zipfile
from pathlib import Path

import cv2
import numpy as np

from .image_pipeline import detect_faces


def prepare(archive: Path, output: Path):
    output.mkdir(parents=True, exist_ok=False)
    (output / 'images').mkdir()
    records, previews = [], []
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if entry.is_dir() or Path(entry.filename).suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp'}:
                continue
            if entry.file_size > 30 * 1024 * 1024:
                raise ValueError('image entry exceeds 30MB')
            raw = source.read(entry)
            image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                records.append(dict(source=entry.filename, status='DECODE_FAILED'))
                continue
            height, width = image.shape[:2]
            scale = min(1, 1600 / max(height, width))
            normalized = cv2.resize(image, (round(width * scale), round(height * scale))) if scale < 1 else image
            image_id = f'image-{len(records)+1:03d}'
            relative = f'images/{image_id}.jpg'
            ok, encoded = cv2.imencode('.jpg', normalized, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise ValueError('JPEG encode failed')
            (output / relative).write_bytes(encoded.tobytes())
            faces = detect_faces(normalized)
            records.append(dict(id=image_id, path=relative, source=entry.filename,
                                sha256=hashlib.sha256(raw).hexdigest(), width=width, height=height,
                                normalizedWidth=normalized.shape[1], normalizedHeight=normalized.shape[0],
                                detectedFaces=len(faces), status='READY',
                                boxes=[face.__dict__ for face in faces]))
            preview = normalized.copy()
            for index, face in enumerate(faces, 1):
                cv2.rectangle(preview, (face.x, face.y), (face.x+face.width, face.y+face.height), (0, 220, 0), 3)
                cv2.putText(preview, str(index), (face.x, max(18, face.y)), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 220, 0), 2)
            thumb = np.full((240, 320, 3), 245, np.uint8)
            ratio = min(320 / preview.shape[1], 210 / preview.shape[0])
            small = cv2.resize(preview, (round(preview.shape[1]*ratio), round(preview.shape[0]*ratio)))
            thumb[:small.shape[0], :small.shape[1]] = small
            cv2.putText(thumb, f'{image_id} faces={len(faces)}', (5, 232), cv2.FONT_HERSHEY_SIMPLEX, .5, (20, 20, 20), 1)
            previews.append(thumb)
            print(f'{image_id}: {len(faces)} detections', flush=True)
    (output / 'inventory.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    with (output / 'manifest.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['path', 'group'])
        writer.writerows((row['path'], 'unreviewed') for row in records if row['status'] == 'READY')
    with (output / 'review.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['id', 'detectedFaces', 'manualFaceCount', 'sceneGroup', 'sourceLicense', 'notes'])
        writer.writerows((row['id'], row['detectedFaces'], '', '', '', '') for row in records if row['status'] == 'READY')
    if previews:
        while len(previews) % 4:
            previews.append(np.full((240, 320, 3), 245, np.uint8))
        sheet = np.vstack([np.hstack(previews[i:i+4]) for i in range(0, len(previews), 4)])
        ok, encoded = cv2.imencode('.jpg', sheet)
        (output / 'detection-contact-sheet.jpg').write_bytes(encoded.tobytes())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.archive, args.output)
