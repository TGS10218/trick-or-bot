"""설정 파일 기준 경로를 해석하고 게임 관리자 하나만 실행한다."""

import os
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from tob_game.level_loader import config_path, LevelConfigError
import yaml


def manager(context):
    """명시한 level_path → 환경변수 → 파라미터 YAML 순서로 경로를 선택한다."""
    share = Path(get_package_share_directory('tob_game'))
    params = config_path(LaunchConfiguration('params_file').perform(context),
                         share / 'config/game_manager.yaml')
    try:
        with params.open(encoding='utf-8') as stream:
            data = yaml.safe_load(stream)
        configured = data['game_manager']['ros__parameters'].get('level_path')
    except (OSError, UnicodeError, yaml.YAMLError, KeyError, TypeError, AttributeError) as exc:
        raise LevelConfigError(f'{params}: level_path: 운영 설정을 읽을 수 없습니다 ({exc})') from exc
    selected = LaunchConfiguration('level_path').perform(context)
    if not selected:
        selected = os.environ.get('TOB_LEVEL_PATH')
        if selected is not None and (
                not selected.strip() or not Path(selected).expanduser().is_absolute()):
            raise LevelConfigError('TOB_LEVEL_PATH: 절대 공통 레벨 경로가 필요합니다')
    if selected is None and (not isinstance(configured, str) or not configured.strip()):
        raise LevelConfigError(f'{params}: level_path: 공통 레벨 경로가 없습니다')
    # YAML에 적힌 상대 경로는 해당 YAML의 부모를 기준으로 한다.
    path = config_path(selected if selected is not None else configured, params)
    return [
        LogInfo(msg=f'공통 레벨: {path} / 운영 설정: {params}'),
        Node(package='tob_game', executable='game_manager', output='screen', parameters=[
            str(params), {'level_path': str(path),
                          'use_sim_time': ParameterValue(
                              LaunchConfiguration('use_sim_time'), value_type=bool)},
        ]),
    ]


def generate_launch_description():
    """레벨 경로, 운영 설정, ROS 시계 선택을 실행 인자로 받는다."""
    share = Path(get_package_share_directory('tob_game'))
    return LaunchDescription([
        DeclareLaunchArgument('params_file',
                              default_value=str(share / 'config/game_manager.yaml')),
        DeclareLaunchArgument('level_path', default_value='',
                              description='비우면 TOB_LEVEL_PATH 또는 파라미터 YAML 경로 사용'),
        DeclareLaunchArgument('use_sim_time', default_value='false'),
        OpaqueFunction(function=manager),
    ])
