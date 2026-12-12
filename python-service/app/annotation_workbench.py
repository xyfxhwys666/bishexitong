"""Generate a local, standalone manual face-box review page."""
import argparse
import base64
import json
from pathlib import Path


def generate(dataset: Path, output: Path):
    records = json.loads((dataset / 'inventory.json').read_text(encoding='utf-8'))
    images = []
    root = dataset.resolve()
    for row in records:
        if row.get('status') != 'READY':
            continue
        path = (root / row['path']).resolve()
        if not path.is_relative_to(root):
            raise ValueError('image path outside dataset')
        images.append(dict(id=row['id'], width=row['normalizedWidth'], height=row['normalizedHeight'],
                           predictions=row.get('boxes', []),
                           src='data:image/jpeg;base64,' + base64.b64encode(path.read_bytes()).decode()))
    data = json.dumps(images).replace('<', '\\u003c')
    template = Path(__file__).with_name('annotation_workbench.html').read_text(encoding='utf-8')
    output.write_text(template.replace('__DATASET__', data), encoding='utf-8')
    print(f'Generated local review page with {len(images)} images')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    generate(args.dataset, args.output)
