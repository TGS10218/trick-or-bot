#!/usr/bin/env python3
# 실제 로더로 아트 미리보기용 세션 스냅샷(frontend/.art-preview/session.json)을 내보내는 도구.
# 브리지를 시작하지 않으며, 결과물은 폐기해도 되는 생성 파일이다.

"""Export disposable art preview data from the real loader. Never starts a bridge.

Run from any directory. This snapshot is generated output, not a second editable
level source. Production reads /api/session and /ws/game as before.
"""
import argparse
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from backend.app.levels import load_level_config, load_map, load_levels, public_session


def preview_snapshot(cfg):
    pose = lambda p: [p['x'], p['y'], p['yaw']]
    return {
        'previewOnly': True,
        'source': {key: str(Path(cfg[value]).relative_to(REPO))
                   if Path(cfg[value]).is_relative_to(REPO) else str(cfg[value])
                   for key, value in [('display', '_display_path'), ('level', '_level_path'), ('map', '_map_path')]},
        'session': public_session(cfg, mock=True),
        # Initial poses only for this disconnected specimen; never applied to live robots.
        'pose': pose(cfg['pumpkin_start']),
        'boo': pose(cfg['boo_start']),
        'collected': [],
        'gate': {'op': None, 'dw': None, 'need': 0},
    }


def write_snapshot(payload, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Preview snapshot: {output} (no bridge/robot connection)')
    return payload


def export_preview(config, output):
    cfg = load_level_config(config)
    cfg['map'] = load_map(Path(cfg['_map_path']))
    return write_snapshot(preview_snapshot(cfg), output)


def export_catalog(output):
    levels = [preview_snapshot(cfg) for cfg in load_levels().values()]
    return write_snapshot({**levels[0], 'levels': levels}, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(REPO / 'backend/config/level1.yaml'))
    parser.add_argument('--output', default=str(REPO / 'frontend/.art-preview/session.json'))
    parser.add_argument('--all-levels', action='store_true', help='Export every actual backend display config.')
    args = parser.parse_args()
    if args.all_levels:
        export_catalog(args.output)
    else:
        export_preview(args.config, args.output)
