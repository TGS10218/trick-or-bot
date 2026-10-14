# 시뮬레이션 launch 구성(스폰·AMCL 초기 자세, game_manager 외부 파라미터)이 공통 설정과 맞는지 검사.

"""ROS launch 객체만 구성한다. Gazebo·로봇·AMCL 프로세스는 실행하지 않는다."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytest.importorskip('launch', reason='ROS launch가 없어 구성 시험을 생략합니다')
from launch import LaunchContext

from backend.app.levels import load_level_config

REPO = Path(__file__).resolve().parents[2]


def module_at(name, path):
    """파일 이름에 점이 있는 launch를 실행 없이 불러온다."""
    spec = importlib.util.spec_from_file_location(name, REPO / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_simulation_spawn_and_amcl_use_common_yaw(config_files, monkeypatch, tmp_path):
    """역할·스폰·AMCL 시작 위치와 yaw_rad 변환을 확인한다."""
    sim = module_at('simulation_fixture', 'simulation/launch/pumpkin_run_sim.launch.py')
    display, _, common = config_files
    share = tmp_path / 'navigation'
    (share / 'config').mkdir(parents=True)
    (share / 'config/localization.yaml').write_text(
        yaml.safe_dump({'amcl': {'ros__parameters': {'preserved': 9}}}), encoding='utf-8')
    monkeypatch.setattr(sim, 'get_package_share_directory', lambda name: str(share))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    processes = []

    def process(**kwargs):
        processes.append(kwargs)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(sim, 'ExecuteProcess', process)
    monkeypatch.setattr(sim, 'TimerAction', lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(sim, 'Node', lambda **kwargs: SimpleNamespace(**kwargs))
    context = LaunchContext()
    context.launch_configurations.update(backend_config=str(display), level_path='',
                                         model='standard', boo_model='lite')
    sim.robots(context)
    mapped = load_level_config(display)
    for robot, role in [('robot1', 'boo'), ('robot2', 'pumpkin')]:
        pose = common['layout']['start_poses'][role]
        spawn = next(p for p in processes if p['name'] == f'spawn_{robot}')
        assert f'x:={pose["x"]}' in spawn['cmd']
        assert f'y:={pose["y"]}' in spawn['cmd']
        assert f'yaw:={pose["yaw_rad"]}' in spawn['cmd']
        localization = next(p for p in processes if p['name'] == f'localization_{robot}')
        assert 'use_sim_time:=true' in localization['cmd']
        assert f'map:={mapped["_map_path"]}' in localization['cmd']
        output = tmp_path / f'pumpkin_run_amcl_{robot}.yaml'
        amcl = yaml.safe_load(output.read_text())['amcl']['ros__parameters']
        assert amcl['initial_pose'] == {'x': pose['x'], 'y': pose['y'], 'z': 0.0,
                                        'yaw': pose['yaw_rad']}
        assert amcl['preserved'] == 9


def test_manager_external_params_relative_path(config_files, monkeypatch):
    """사용자 파라미터 YAML의 상대 경로와 명시적 덮어쓰기 우선순위를 검증한다."""
    launch = module_at('manager_fixture', 'ros2_ws/src/tob_game/launch/game_manager.launch.py')
    display, path, _ = config_files
    params = display.parent / 'manager.yaml'
    params.write_text(yaml.safe_dump({'game_manager': {'ros__parameters': {
        'level_path': '../shared/level.yaml'}}}), encoding='utf-8')
    monkeypatch.setattr(launch, 'get_package_share_directory',
                        lambda name: str(REPO / 'ros2_ws/src/tob_game'))
    monkeypatch.setattr(launch, 'Node', lambda **kwargs: SimpleNamespace(**kwargs))
    context = LaunchContext()
    context.launch_configurations.update(params_file=str(params), level_path='', use_sim_time='false')
    node = launch.manager(context)[1]
    assert node.parameters[1]['level_path'] == str(path)
    monkeypatch.setenv('TOB_LEVEL_PATH', str(path.parent / 'environment.yaml'))
    assert launch.manager(context)[1].parameters[1]['level_path'].endswith('environment.yaml')
    context.launch_configurations['level_path'] = str(path)
    assert launch.manager(context)[1].parameters[1]['level_path'] == str(path)
