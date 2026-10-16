# TrickOrBot 구현 지침 v2
# [공통 구현 원칙]
# - 아래 내용은 구현할 기능의 설명이며, 현재 기능이 구현되어 있다는 뜻은 아니다.
# - ROS 2 Jazzy와 현재 패키지 구조를 기준으로 최소한의 구현을 작성한다.
# - docs/interfaces.md와 관련 .msg/.srv 파일을 확인하고 공통 규격을 따른다.
# - 필수 규격이나 게임 규칙이 미정이면 필요한 결정 사항을 먼저 명시한다.
# - 미정인 값을 실제 장비에서 확인한 값처럼 사용하지 않는다.
# - 기존 ROS/Nav2 기능과 공통 모듈을 재사용하고 같은 기능을 중복 구현하지 않는다.
# - 요청하지 않은 패키지, 외부 서버, DB, 플러그인 구조는 추가하지 않는다.
# - 단순한 기능을 불필요한 클래스 계층이나 여러 보조 파일로 나누지 않는다.
# - 필요한 입력 검사와 안전 처리는 구현하되 자동 복구 기능을 임의로 확대하지 않는다.
# - 이 파일의 완료 기준을 만족하면 추가 기능 구현을 멈춘다.
#
# [역할]
# 중앙 PC에서 사용할 게임 구성요소의 실행을 연결한다.
# [입력]
# 지도 경로, 레벨, 로봇 설정, 실물·시뮬레이션 모드와 use_sim_time.
# [구현]
# 이 패키지의 하위 launch를 필요한 조합으로 포함한다.
# 각 노드의 실행 위치를 정하고 원격 로봇의 노드를 PC에서 중복 실행하지 않는다.
# [실패 처리]
# 필수 파일이 없으면 어느 설정이 없는지 알 수 있게 한다.
# [범위]
# 기존 simulation 실행 파일과 웹 실행 절차는 내용을 확인한 후 연결한다.
# SSH 배포·자동 설치·프로세스 관리 시스템까지 구현하지 않는다.
# [완료 기준]
# 선택한 모드의 노드만 실행되고 네임스페이스·시각 설정이 일치한다.
#
# [구현 메모]
# - 실행 노드는 모두 중앙 PC에서 돈다. TurtleBot 드라이버·센서·도킹은 로봇에서 이미 실행 중이어야 한다.
# - 각 부분은 인자로 끌 수 있다: localization, perception, robot, game, navigation, pumpkin_nav2, rviz, web.
# - 저장소 위치는 TOB_REPO → 이 파일의 실제 경로(--symlink-install) 순서로 찾는다.
#   찾으면 소스의 level1.yaml을 game_manager와 웹 서버에 같은 절대 경로로 넘긴다.
# - SafetyState 발행자(safety_supervisor)는 아직 없다. 시험용 허가는 test_safety.launch.py로 따로 띄운다.

import os
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, GroupAction,
                            IncludeLaunchDescription, LogInfo, OpaqueFunction)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration

LEVEL = 'ros2_ws/src/tob_game/config/levels/level1.yaml'
PARTS = {
    'localization': '두 로봇 AMCL·지도·robot_pose_node',
    'perception': 'Boo 카메라 탐지·target_localizer (GPU)',
    'robot': '펌킨 velocity_gate·collision_monitor',
    'game': 'game_manager·pumpkin_controller',
    'navigation': 'Boo Nav2·boo_controller',
    'pumpkin_nav2': 'Pumpkin 복귀용 Nav2·return_home (자동 언도킹·처음 위치·도크 복귀)',
}


def _find_repo() -> Path | None:
    candidates = [os.environ.get('TOB_REPO', ''), *Path(__file__).resolve().parents]
    for c in candidates:
        if c and (Path(c) / 'backend/app/main.py').is_file():
            return Path(c)
    return None


def _include(name, condition, **args):
    path = Path(get_package_share_directory('tob_bringup')) / 'launch' / f'{name}.launch.py'
    return GroupAction(condition=condition, actions=[IncludeLaunchDescription(
        PythonLaunchDescriptionSource(str(path)), launch_arguments=args.items())])


def _setup(context):
    use_sim_time = LaunchConfiguration('use_sim_time')
    repo = _find_repo()
    level = (LaunchConfiguration('level_path').perform(context)
             or os.environ.get('TOB_LEVEL_PATH', ''))
    if not level and repo is not None:
        level = str(repo / LEVEL)
    actions = [LogInfo(msg=f'저장소: {repo or "찾지 못함 (TOB_REPO 지정)"} / 레벨: {level or "기본값"}')]

    on = {p: IfCondition(LaunchConfiguration(p)) for p in PARTS}
    # level_path를 넘기지 않으면 위에서 선언한 빈 값('')이 그대로 상속되어 return_home이 시작 위치를 못 읽는다
    level_arg = {'level_path': level} if level else {}
    actions += [
        _include('localization', on['localization'], use_sim_time=use_sim_time),
        _include('perception', on['perception'], use_sim_time=use_sim_time,
                 debug=LaunchConfiguration('debug')),
        _include('robot', on['robot'], use_sim_time=use_sim_time,
                 collision_monitor=LaunchConfiguration('collision_monitor')),
        _include('game', on['game'], use_sim_time=use_sim_time, level_path=level),
        _include('navigation', on['navigation'], namespace='robot1',
                 use_sim_time=use_sim_time, **level_arg),
        _include('pumpkin_nav2', on['pumpkin_nav2'], namespace='robot2',
                 use_sim_time=use_sim_time, **level_arg),
    ]

    viz = Path(get_package_share_directory('turtlebot4_viz')) / 'launch/view_navigation.launch.py'
    for ns in ('robot1', 'robot2'):
        actions.append(GroupAction(condition=IfCondition(LaunchConfiguration('rviz')), actions=[
            IncludeLaunchDescription(PythonLaunchDescriptionSource(str(viz)),
                                     launch_arguments={'namespace': f'/{ns}'}.items())]))

    if LaunchConfiguration('web').perform(context) == 'true':
        python = repo / 'backend/.venv/bin/python' if repo else None
        if python is None or not python.is_file():
            actions.append(LogInfo(msg=f'웹 서버를 실행하지 않음: {python or "저장소"}가 없습니다. '
                                       'README 설치 절차로 backend/.venv를 만들거나 web:=false로 실행'))
        else:
            env = {'TOB_LEVEL_PATH': level} if level else {}
            actions.append(ExecuteProcess(
                cmd=[str(python), '-m', 'uvicorn', 'app.main:app',
                     '--host', '0.0.0.0', '--port', LaunchConfiguration('web_port')],
                cwd=str(repo / 'backend'), additional_env=env, output='screen', name='web'))
    return actions


def generate_launch_description():
    args = [
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('level_path', default_value='',
                              description='비우면 TOB_LEVEL_PATH → 저장소 소스의 level1.yaml'),
        DeclareLaunchArgument('debug', default_value='false', choices=['true', 'false'],
                              description='탐지 디버그 영상 발행'),
        DeclareLaunchArgument('collision_monitor', default_value='true', choices=['true', 'false'],
                              description='펌킨 라이다 충돌 방지 (robot.launch.py)'),
        DeclareLaunchArgument('rviz', default_value='false', choices=['true', 'false'],
                              description='두 로봇 RViz (초기 위치 지정용)'),
        DeclareLaunchArgument('web', default_value='true', choices=['true', 'false'],
                              description='게임 웹 서버(uvicorn) 실행'),
        DeclareLaunchArgument('web_port', default_value='8000'),
    ]
    args += [DeclareLaunchArgument(p, default_value='true', choices=['true', 'false'],
                                   description=d) for p, d in PARTS.items()]
    return LaunchDescription(args + [OpaqueFunction(function=_setup)])
