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
# 각 로봇에 필요한 로컬 안전 구성요소를 실행한다.
# [입력]
# 로봇 역할, 네임스페이스, 안전 설정, 센서·속도 토픽 연결.
# [구현]
# velocity_gate와 Collision Monitor를 올바른 순서로 연결한다.
# 필요한 lifecycle 활성화는 기존 ROS/Nav2 방식을 사용한다.
# [실패 처리]
# 미설정된 필수 연결을 정상 구성처럼 실행하지 않는다.
# [범위]
# 이미 실행 중인 TurtleBot 드라이버·센서 노드를 중복 실행하지 않는다.
# [완료 기준]
# 해당 로봇의 모든 이동 요청이 로컬 안전 경로를 거친다.
#
# [구현 메모]
# - Pumpkin: velocity_gate만 실행한다. Collision Monitor 설정 전이라 게이트가 cmd_vel에 바로 발행한다.
# - Boo: Nav2(navigation.launch.py)의 collision_monitor가 cmd_vel 앞단을 맡으므로 여기서 실행하지 않는다.

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    safety = Path(get_package_share_directory('tob_safety')) / 'config/safety.yaml'
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('safety_params', default_value=str(safety)),
        # safety.yaml의 pumpkin_velocity_gate 항목과 이름이 맞아야 한다
        Node(package='tob_safety', executable='velocity_gate', name='pumpkin_velocity_gate',
             output='screen',
             parameters=[LaunchConfiguration('safety_params'),
                         {'use_sim_time': ParameterValue(LaunchConfiguration('use_sim_time'),
                                                         value_type=bool)}]),
    ])
