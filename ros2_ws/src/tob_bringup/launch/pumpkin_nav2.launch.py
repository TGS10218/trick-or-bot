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
[범위]
위치추정(AMCL, map_server)은 localization.launch.py가 맡으므로 여기서 실행하지 않는다. 처음 위치가 알려져야(RViz 또는 복귀 노드의 자동 알림)
lifecycle_manager가 모두 활성화한다.
"""

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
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

    return [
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


def generate_launch_description():
    control_share = get_package_share_directory('tob_control')
    return LaunchDescription([
        DeclareLaunchArgument('namespace', default_value='robot2', description='Pumpkin 로봇 네임스페이스'),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('params_file',
                              default_value=PathJoinSubstitution([control_share, 'config', 'nav2_pumpkin.yaml'])),
        DeclareLaunchArgument('cmd_vel_topic', default_value='cmd_vel',
                              description='Nav2 속도 명령 출력 토픽(네임스페이스 기준). 기본 cmd_vel = /robot2/cmd_vel'),
        OpaqueFunction(function=_setup),
    ])
