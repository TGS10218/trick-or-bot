"""Pumpkin(/robot2)의 자동 복귀 전용 경량 Nav2를 항상 켜 둔다.

[역할]
게임이 끝나면 return_home_node(robot2)가 도크 앞으로 Nav2 이동 목표를 보낸다. 그때 Nav2를 새로 켜면 약 15초가 걸리고 PC 부하가
급증하므로(2026-10-12 실측: 켜는 동안 Boo Nav2의 첫 목표가 실패), 처음부터 켜 두고 return_home_node는 manage_nav2:=false로 쓴다.
[구성]
planner_server, controller_server, behavior_server, bt_navigator와 이들을 활성화하는 lifecycle_manager_navigation만 켠다.
(smoother, route, waypoint_follower, docking_server, velocity_smoother, collision_monitor는 켜지 않는다. 도킹은 Create 3의 Dock 액션이다.)
[입력]
namespace(기본 robot2), use_sim_time, params_file(tob_control/config/nav2_pumpkin.yaml),
cmd_vel_topic(기본 cmd_vel: Nav2의 기본 출력으로 /robot2/cmd_vel에 바로 낸다).
[속도 명령 경로]
기본은 컨트롤러가 /robot2/cmd_vel(TwistStamped)로 바로 낸다. 안전 감독(SafetyState)과 control_mode가 갖춰져 Nav2 이동도 팀의 안전 경로
(velocity_gate → collision_monitor)를 거치게 하려면 cmd_vel_topic:=cmd_vel_gate로 바꾼다(collision_monitor가 켜져 있을 때만 움직인다).
[통신 환경]
이 launch가 켜는 모든 프로세스는 ROS_SUPER_CLIENT=False로 실행한다. 터미널이 /etc/turtlebot4_discovery/setup.bash의 기본값(True)을 그대로 쓰면
Nav2 생명주기 전환의 응답이 유실돼 bt_navigator가 활성이 안 되고 목표가 "Action server is inactive"로 계속 거절된다
(2026-10-12 실측, 지난 프로젝트 트러블슈팅과 같은 증상). 일반 노드는 False, 목록 확인·rosbag 터미널만 True가 팀 규칙(SR-006)이다.
[Nav2 재시작 감시]
tob_control/nav2_watchdog이 lifecycle_manager_navigation의 상태를 지켜보고, 60초 안에 모두 active가 안 되면 RESET → STARTUP을 최대 5번 다시 요청한다
(nav2_watchdog:=false로 끈다).
[복귀 노드]
같은 launch가 Pumpkin의 return_home_node(manage_nav2:=false)도 켠다(return_home:=false로 끈다). 시작 때 자동 언도킹·처음 위치 알림,
게임 종료 뒤 탈출존에서 +y로 빠져나온 뒤 도크로 복귀·도킹을 맡는다.
[범위]
위치추정(AMCL, map_server)은 localization.launch.py가 맡으므로 여기서 실행하지 않는다. 처음 위치가 알려져야(RViz 또는 복귀 노드의 자동 알림)
lifecycle_manager가 모두 활성화한다.
"""

import os
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, LogInfo, OpaqueFunction, SetEnvironmentVariable
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from nav2_common.launch import RewrittenYaml


def _setup(context):
    ns = LaunchConfiguration('namespace').perform(context).strip('/')
    ns_abs = '/' + ns
    # 설정 파일의 최상위 키(controller_server 등)에 네임스페이스를 붙여야 /robot2/controller_server가 값을 읽는다(Nav2 기본 launch와 같은 방식)
    params = RewrittenYaml(source_file=LaunchConfiguration('params_file'), root_key=ns, param_rewrites={}, convert_types=True)
    sim = {'use_sim_time': LaunchConfiguration('use_sim_time')}
    cmd_vel = LaunchConfiguration('cmd_vel_topic').perform(context)
    tf = [('/tf', 'tf'), ('/tf_static', 'tf_static')]
    # 코스트맵의 scan 구독이 <ns>/<코스트맵 이름>/scan으로 풀리므로 로봇의 <ns>/scan으로 맞춘다(turtlebot4_navigation과 같은 방식)
    scan = [(f'{ns_abs}/global_costmap/scan', f'{ns_abs}/scan'), (f'{ns_abs}/local_costmap/scan', f'{ns_abs}/scan')]

    def server(executable, extra=()):
        return Node(package='nav2_' + {'controller_server': 'controller', 'planner_server': 'planner',
                                       'behavior_server': 'behaviors', 'bt_navigator': 'bt_navigator'}[executable],
                    executable=executable, name=executable, namespace=ns, output='screen',
                    parameters=[params, sim], remappings=tf + scan + list(extra))

    return_home = Node(
        package='tob_control', executable='return_home_node', name='return_home', namespace=ns, output='screen',
        parameters=[LaunchConfiguration('control_params'),
                    {'use_sim_time': LaunchConfiguration('use_sim_time'), 'manage_nav2': False,
                     'level_path': LaunchConfiguration('level_path')}],
        condition=IfCondition(LaunchConfiguration('return_home')))

    watchdog = Node(
        package='tob_control', executable='nav2_watchdog', name='nav2_watchdog', namespace=ns, output='screen',
        parameters=[{'use_sim_time': LaunchConfiguration('use_sim_time')}],
        condition=IfCondition(LaunchConfiguration('nav2_watchdog')))

    # 상대 로봇(Boo) 위치를 가상 장애물로 local costmap에 알린다(Boo가 라이다에 가는 기둥으로만 보여 몸이 닿을 때까지 다가가던 문제, 2026-10-15)
    peer_obstacle = Node(
        package='tob_control', executable='peer_obstacle_node', name='peer_obstacle', namespace=ns, output='screen',
        parameters=[LaunchConfiguration('control_params'), {'use_sim_time': LaunchConfiguration('use_sim_time')}],
        condition=IfCondition(LaunchConfiguration('peer_obstacle')))

    return [
        return_home,
        watchdog,
        peer_obstacle,
        server('controller_server', [('cmd_vel', cmd_vel)]),
        server('planner_server'),
        server('behavior_server', [('cmd_vel', cmd_vel)]),
        server('bt_navigator'),
        Node(package='nav2_lifecycle_manager', executable='lifecycle_manager', name='lifecycle_manager_navigation',
             namespace=ns, output='screen',
             parameters=[{'autostart': True,
                          'node_names': ['controller_server', 'planner_server', 'behavior_server', 'bt_navigator']},
                         params, sim]),
    ]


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
    return LaunchDescription([
        OpaqueFunction(function=_super_client_guard),       # 값을 바꾸기 전에 원래 값을 보고 안내한다
        SetEnvironmentVariable('ROS_SUPER_CLIENT', 'False'),
        DeclareLaunchArgument('namespace', default_value='robot2', description='Pumpkin 로봇 네임스페이스'),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('params_file',
                              default_value=PathJoinSubstitution([control_share, 'config', 'nav2_pumpkin.yaml'])),
        DeclareLaunchArgument('cmd_vel_topic', default_value='cmd_vel',
                              description='Nav2 속도 명령 출력 토픽(네임스페이스 기준). 기본 cmd_vel = /robot2/cmd_vel'),
        DeclareLaunchArgument('return_home', default_value='true', choices=['true', 'false'],
                              description='Pumpkin 복귀 노드를 함께 실행할지(시작 때 자동 언도킹·처음 위치, 게임 종료 뒤 탈출존에서 빠져나와 도크 복귀)'),
        DeclareLaunchArgument('nav2_watchdog', default_value='true', choices=['true', 'false'],
                              description='Nav2 lifecycle manager가 시작에 실패하면 RESET → STARTUP을 다시 요청하는 감시 노드를 함께 실행할지'),
        DeclareLaunchArgument('peer_obstacle', default_value='true', choices=['true', 'false'],
                              description='상대 로봇(Boo) 위치를 가상 장애물로 local costmap에 알리는 노드를 함께 실행할지'),
        DeclareLaunchArgument('control_params',
                              default_value=PathJoinSubstitution([control_share, 'config', 'control.yaml'])),
        DeclareLaunchArgument('level_path', default_value=_default_level()),
        OpaqueFunction(function=_setup),
    ])
