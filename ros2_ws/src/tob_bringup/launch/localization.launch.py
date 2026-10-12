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
# 공통 지도와 두 로봇의 위치추정 구성을 실행한다.
# [입력]
# 지도 경로, amcl.yaml, robots.yaml, use_sim_time.
# [구현]
# 지도 서버와 필요한 로봇별 AMCL, robot_pose_node를 연결한다.
# 로봇별 센서·TF·프레임 설정을 구분하고 필요한 lifecycle을 활성화한다.
# [실패 처리]
# 지도나 필수 설정이 없으면 원인을 알린다.
# [범위]
# 좌표 변환 알고리즘이나 새 위치추정 알고리즘을 launch 안에 작성하지 않는다.
# [완료 기준]
# 두 로봇이 같은 지도 기준에서 각각 위치를 제공하고 TF가 충돌하지 않는다.
#
# [구현 메모]
# - 두 지도는 좌표가 서로 맞지 않는다(2026-10-11 벽 비교). 순찰 지점은 holloween_boo,
#   레벨 배치는 holloween_pumpkin 기준이라 로봇별로 자기 지도를 쓴다. 지도 통합은 팀 결정 [확인 필요].
# - AMCL은 turtlebot4_navigation/localization.launch.py를 그대로 쓰고, 초기 위치는 RViz로 지정한다.

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

ROBOTS = (('boo', 'robot1', 'holloween_boo.yaml'),
          ('pumpkin', 'robot2', 'holloween_pumpkin.yaml'))


def _robot(role, ns):
    """로봇 하나의 AMCL·지도 서버와 robot_pose_node. 인자가 다른 로봇으로 새지 않게 묶는다."""
    tb4_launch = Path(get_package_share_directory('turtlebot4_navigation')) / 'launch'
    pose_params = Path(get_package_share_directory('tob_localization')) / 'config/amcl.yaml'
    use_sim_time = LaunchConfiguration('use_sim_time')
    return GroupAction(condition=IfCondition(LaunchConfiguration(role)), actions=[
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(tb4_launch / 'localization.launch.py')),
            launch_arguments={'namespace': ns, 'map': LaunchConfiguration(f'{role}_map'),
                              'use_sim_time': use_sim_time,
                              'use_composition': 'False'}.items()),
        # amcl.yaml의 /robotN/robot_pose_node 항목과 이름이 맞아야 한다
        Node(package='tob_localization', executable='robot_pose_node',
             name='robot_pose_node', namespace=ns, output='screen',
             parameters=[str(pose_params), {'use_sim_time': use_sim_time}],
             remappings=[('/tf', f'/{ns}/tf'), ('/tf_static', f'/{ns}/tf_static')]),
    ])


def generate_launch_description():
    maps = Path(get_package_share_directory('tob_bringup')) / 'maps'
    args = [DeclareLaunchArgument('use_sim_time', default_value='false',
                                  choices=['true', 'false'])]
    for role, ns, map_file in ROBOTS:
        args += [DeclareLaunchArgument(role, default_value='true', choices=['true', 'false'],
                                       description=f'{role}({ns}) 위치추정 실행'),
                 DeclareLaunchArgument(f'{role}_map', default_value=str(maps / map_file))]
    return LaunchDescription(args + [_robot(role, ns) for role, ns, _ in ROBOTS])
