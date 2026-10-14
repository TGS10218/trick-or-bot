# 로봇·브리지 없이 아트 미리보기 JSON을 내보내는 경로가 세션 직렬화를 그대로 재사용하는지 검사.

"""Disconnected art export reuses the session serializer and never loads a bridge."""

import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from backend.app.levels import load_level, public_session
from backend.tools import export_art_preview


REPO = Path(__file__).resolve().parents[2]


def test_preview_catalog_contains_five_actual_levels_with_shared_map(tmp_path, monkeypatch):
    monkeypatch.delenv('TOB_LEVEL_PATH', raising=False)
    snapshot = export_art_preview.export_catalog(tmp_path / 'catalog.json')
    assert [item['session']['lv'] for item in snapshot['levels']] == [1, 2, 3, 4, 5]
    for item in snapshot['levels']:
        assert item['session']['map'] == snapshot['session']['map']
        configured = public_session(load_level(item['session']['lv']), mock=True)
        assert item['session']['candies'] == configured['candies']
        assert item['session']['treatZones'] == configured['treatZones']
        assert item['session']['artZones'] == configured['artZones']
        assert item['session']['gate'] == snapshot['session']['gate']
        assert item['session']['time'] == configured['time']


def test_preview_reuses_session_boundary_and_shared_start_poses(config_files, tmp_path, monkeypatch):
    display, _, common = config_files
    serializer = Mock(wraps=public_session)
    monkeypatch.setattr(export_art_preview, 'public_session', serializer)
    output = tmp_path / 'preview/session.json'
    snapshot = export_art_preview.export_preview(display, output)
    serializer.assert_called_once()
    assert serializer.call_args.kwargs == {'mock': True}
    assert snapshot['session'] == public_session(load_level(1, display_path=display), mock=True)
    assert json.loads(output.read_text(encoding='utf-8')) == snapshot
    assert snapshot['previewOnly'] is True
    for role, field in [('pumpkin', 'pose'), ('boo', 'boo')]:
        pose = common['layout']['start_poses'][role]
        assert snapshot[field] == [pose['x'], pose['y'], pose['yaw_rad']]
    assert snapshot['collected'] == [] and snapshot['gate']['op'] is None


@pytest.mark.parametrize('cwd', ['root', 'backend', 'other'])
def test_offline_preview_paths_and_no_bridge_imports(config_files, tmp_path, cwd):
    display, common_path, _ = config_files
    output = tmp_path / f'preview-{cwd}.json'
    folder = {'root': REPO, 'backend': REPO / 'backend', 'other': tmp_path}[cwd]
    # Execute the real CLI in a fresh process. Any bridge, ROS runtime, or API
    # startup import fails immediately, before it could connect to a robot.
    code = '''
import builtins
import runpy
import sys
original = builtins.__import__
def guarded(name, globals=None, locals=None, fromlist=(), level=0):
    if (name.startswith(('rclpy', 'ament_index_python', 'tob_interfaces', 'backend.app.bridge'))
            or name in ('bridge', 'backend.app.main', 'main')):
        raise AssertionError('Offline art export imported runtime control: ' + name)
    return original(name, globals, locals, fromlist, level)
builtins.__import__ = guarded
script, config, output = sys.argv[1:]
sys.argv = [script, '--config', config, '--output', output]
runpy.run_path(script, run_name='__main__')
assert not any(name.startswith(('backend.app.bridge', 'rclpy')) for name in sys.modules)
'''
    env = {**os.environ, 'PYTHONPATH': str(REPO)}
    env.pop('TOB_LEVEL_PATH', None)
    subprocess.run([sys.executable, '-c', code, str(REPO / 'backend/tools/export_art_preview.py'),
                    str(display), str(output)], cwd=folder, env=env, check=True,
                   capture_output=True, text=True)
    snapshot = json.loads(output.read_text(encoding='utf-8'))
    assert snapshot['source'] == {'display': str(display), 'level': str(common_path),
                                  'map': str(tmp_path / 'maps/map.yaml')}
    assert snapshot['session'] == public_session(load_level(1, display_path=display), mock=True)
