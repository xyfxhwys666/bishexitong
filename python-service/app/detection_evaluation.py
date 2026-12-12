"""Evaluate face boxes with one-to-one maximum matching at a fixed IoU."""
import argparse
import csv
import json
from pathlib import Path


def iou(a, b):
    intersection = max(0, min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x'])) * max(
        0, min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y']))
    return intersection / max(1, a['width'] * a['height'] + b['width'] * b['height'] - intersection)


def match_boxes(predictions, truth, threshold=.5):
    edges = [[index for index, box in enumerate(truth) if iou(prediction, box) >= threshold]
             for prediction in predictions]
    matched = {}

    def assign(prediction, visited):
        for target in edges[prediction]:
            if target in visited:
                continue
            visited.add(target)
            if target not in matched or assign(matched[target], visited):
                matched[target] = prediction
                return True
        return False

    tp = sum(assign(index, set()) for index in range(len(predictions)))
    return dict(tp=tp, fp=len(predictions) - tp, fn=len(truth) - tp)


def evaluate(inventory, annotations, threshold):
    rows = []
    for image in inventory:
        image_id = image.get('id')
        if image_id not in annotations:
            continue  # Missing annotation is not an empty ground-truth image.
        counts = match_boxes(image.get('boxes', []), annotations[image_id], threshold)
        rows.append(dict(id=image_id, **counts))
    tp, fp, fn = (sum(row[key] for row in rows) for key in ('tp', 'fp', 'fn'))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return rows, dict(annotatedImages=len(rows), skippedImages=len(inventory) - len(rows),
                      iouThreshold=threshold, tp=tp, fp=fp, fn=fn, precision=precision, recall=recall,
                      f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--annotations', type=Path, required=True,
                        help='JSON object: image-id -> manually reviewed boxes in normalized image pixels')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iou', type=float, default=.5)
    args = parser.parse_args()
    if not 0 < args.iou <= 1:
        parser.error('IoU must be in (0,1]')
    inventory = json.loads(args.inventory.read_text(encoding='utf-8'))
    annotations = json.loads(args.annotations.read_text(encoding='utf-8'))
    rows, summary = evaluate(inventory, annotations, args.iou)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    with (args.output / 'per-image.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['id', 'tp', 'fp', 'fn'])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary))
