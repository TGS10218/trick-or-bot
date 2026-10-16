"""Boo의 자율 이동에 필요한 Nav2와 이동 관리 노드를 함께 실행한다.

[입력]
namespace(기본 robot1), use_sim_time, nav2_params(tob_control/config/nav2.yaml),
control_params(tob_control/config/control.yaml).
[구성]
- turtlebot4_navigation의 nav2.launch.py (플래너·컨트롤러·속도 평활기·충돌 감시)
- boo_controller_node (FSM 결정을 Nav2 목표로 실행)
- nav2_watchdog (기본 켬. Nav2 lifecycle manager가 시작에 실패하거나 active가 안 되면 RESET → STARTUP을 다시 요청한다. nav2_watchdog:=false로 끈다)
- return_home_node (기본 켬. 시작 때 자동 언도킹·처음 위치 알림, 게임 종료 뒤 도크 앞 이동·도킹. return_home:=false로 끈다)
[통신 환경]
이 launch가 켜는 모든 프로세스는 ROS_SUPER_CLIENT=False로 실행한다. 터미널이 /etc/turtlebot4_discovery/setup.bash의 기본값(True)을 그대로 쓰면
Nav2 생명주기 전환의 응답이 유실돼 bt_navigator가 활성이 안 되고 목표가 "Action server is inactive"로 계속 거절된다
(2026-10-12 실측, 지난 프로젝트 트러블슈팅과 같은 증상). 일반 노드는 False, 목록 확인·rosbag 터미널만 True가 팀 규칙(SR-006)이다.
[범위]
위치추정(AMCL, map_server)은 localization.launch.py가 맡으므로 여기서 실행하지 않는다.
"""

import os
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction,
                            SetEnvironmentVariable)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node


def _default_level():
    """레벨 YAML 기본 경로: 환경변수 TOB_LEVEL_PATH가 있으면 그것, 없으면 tob_game의 level1.yaml."""
    env = os.environ.get('TOB_LEVEL_PATH', '')
    if env:
        return env
    return str(Path(get_package_share_directory('tob_game')) / 'config' / 'levels' / 'level1.yaml')


def _super_client_guard(context):
    """터미널이 ROS_SUPER_CLIENT=True여도 이 launch의 프로세스는 False로 실행한다(위 [통신 환경] 참고)."""
    msgs = []
    if os.environ.get('ROS_SUPER_CLIENT', '').lower() == 'true':
        msgs.append(LogInfo(msg='[tob] 터미널이 ROS_SUPER_CLIENT=True라서 이 launch의 노드는 False로 바꿔 실행한다 (Nav2가 활성이 안 되는 문제 예방)'))
    return msgs


def generate_launch_description():
    control_share = get_package_share_directory('tob_control')
    nav_share = get_package_share_directory('turtlebot4_navigation')

    namespace = LaunchConfiguration('namespace')
    use_sim_time = LaunchConfiguration('use_sim_time')

    nav2 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution([nav_share, 'launch', 'nav2.launch.py'])),
        launch_arguments={
            'namespace': namespace,
            'use_sim_time': use_sim_time,
            'params_file': LaunchConfiguration('nav2_params'),
        }.items())

    controller = Node(
        package='tob_control',
        executable='boo_controller_node',
        namespace=namespace,
        parameters=[LaunchConfiguration('control_params'),
                    {'use_sim_time': use_sim_time,
                     # 복귀 노드가 시작 절차(초기 위치·언도킹)를 맡으므로, 복귀 노드를 끄면 시작 준비 신호를 기다리지 않는다
                     'wait_start_ready': LaunchConfiguration('return_home')}],
        output='screen')

    # 게임 종료 뒤 도크 복귀(구성에서 선택한 경우에만 실행). 도크 앞 위치는 레벨 YAML(TOB_LEVEL_PATH)의 시작 위치에서 계산한다.
    return_home = Node(
        package='tob_control',
        executable='return_home_node',
        namespace=namespace,
        parameters=[LaunchConfiguration('control_params'),
                    {'use_sim_time': use_sim_time, 'level_path': LaunchConfiguration('level_path')}],
        condition=IfCondition(LaunchConfiguration('return_home')),
        output='screen')

    # lifecycle manager가 한 번 시작에 실패하면(2026-10-13 실측: base_link→odom TF 지연으로 controller_server bond 실패) 다시 시도하지 않아
    # bt_navigator가 inactive로 남고 모든 이동 목표가 거절된다. 이 노드가 active가 될 때까지 최대 5번 다시 시작한다.
    watchdog = Node(
        package='tob_control',
        executable='nav2_watchdog',
        namespace=namespace,
        parameters=[{'use_sim_time': use_sim_time}],
        condition=IfCondition(LaunchConfiguration('nav2_watchdog')),
        output='screen')

    # 상대 로봇 몸 크기의 가상 장애물(점 고리)을 local costmap에 알린다. 2D 라이다는 상대 로봇을 가는 기둥으로만 봐서(2026-10-15 기록)
    # Boo와 Pumpkin이 서로 닿을 때까지 다가갔다. 게임 RUNNING에서는 빈 구름을 내므로 추격에는 영향이 없다.
    peer_obstacle = Node(
        package='tob_control',
        executable='peer_obstacle_node',
        name='peer_obstacle',
        namespace=namespace,
        parameters=[LaunchConfiguration('control_params'), {'use_sim_time': use_sim_time}],
        condition=IfCondition(LaunchConfiguration('peer_obstacle')),
        output='screen')

    return LaunchDescription([
        OpaqueFunction(function=_super_client_guard),       # 값을 바꾸기 전에 원래 값을 보고 안내한다
        SetEnvironmentVariable('ROS_SUPER_CLIENT', 'False'),
        DeclareLaunchArgument('namespace', default_value='robot1',
                              description='Boo 로봇 네임스페이스'),
        DeclareLaunchArgument('use_sim_time', default_value='false',
                              choices=['true', 'false']),
        DeclareLaunchArgument('nav2_params',
                              default_value=PathJoinSubstitution(
                                  [control_share, 'config', 'nav2.yaml'])),
        DeclareLaunchArgument('control_params',
                              default_value=PathJoinSubstitution(
                                  [control_share, 'config', 'control.yaml'])),
        DeclareLaunchArgument('return_home', default_value='true',
                              choices=['true', 'false'],
                              description='복귀 노드를 함께 실행할지. 이 노드가 시작 때 자동 언도킹·처음 위치 알림, 게임 종료 뒤 도크 복귀·도킹을 맡는다'),
        DeclareLaunchArgument('nav2_watchdog', default_value='true',
                              choices=['true', 'false'],
                              description='Nav2 lifecycle manager가 active가 안 되면 다시 시작하는 감시 노드를 함께 실행할지'),
        DeclareLaunchArgument('peer_obstacle', default_value='true',
                              choices=['true', 'false'],
                              description='상대 로봇(Pumpkin) 위치를 가상 장애물로 local costmap에 알리는 노드를 함께 실행할지'),
        DeclareLaunchArgument('level_path', default_value=_default_level(),
                              description='레벨 YAML(시작 위치·도크 앞 계산). 기본: 환경변수 TOB_LEVEL_PATH 또는 level1.yaml'),
        nav2,
        watchdog,
        peer_obstacle,
        controller,
        return_home,
    ])
