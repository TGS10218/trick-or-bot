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
# 게임 회차 관리와 로봇 행동 노드를 실행한다.
# [입력]
# 레벨 설정, control.yaml, 로봇 연결 정보, use_sim_time.
# [구현]
# game_manager, pumpkin_controller, boo_controller를 실행한다.
# 복귀 기능은 구성에서 선택한 경우에만 활성화한다.
# [실패 처리]
# 필수 게임 설정이 없으면 정상 준비 상태로 표시하지 않는다.
# [범위]
# 노드 시작과 실제 게임 회차 시작을 구분한다.
# 웹 서버·카메라·Nav2를 이 파일에서 중복 실행하지 않는다.
# [완료 기준]
# 명시적인 시작 요청 전에는 게임이 진행되지 않고 노드 연결이 준비된다.
#
# [구현 메모]
# - game_manager는 tob_game의 단독 launch(level_path 해석 포함)를 그대로 포함한다.
# - boo_controller는 Nav2와 함께 navigation.launch.py가 실행하므로 여기서 중복 실행하지 않는다.
# - 자동 복귀는 아직 구현되지 않았다.

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    game_launch = Path(get_package_share_directory('tob_game')) / 'launch/game_manager.launch.py'
    control = Path(get_package_share_directory('tob_control')) / 'config/control.yaml'
    use_sim_time = LaunchConfiguration('use_sim_time')
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('level_path', default_value='',
                              description='비우면 TOB_LEVEL_PATH 또는 game_manager.yaml 경로 사용'),
        DeclareLaunchArgument('control_params', default_value=str(control)),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(game_launch)),
            launch_arguments={'level_path': LaunchConfiguration('level_path'),
                              'use_sim_time': use_sim_time}.items()),
        Node(package='tob_control', executable='pumpkin_controller', name='pumpkin_controller',
             output='screen',
             parameters=[LaunchConfiguration('control_params'),
                         {'use_sim_time': ParameterValue(use_sim_time, value_type=bool)}]),
        Node(package='tob_sound', executable='robot_sound_node', name='robot_sound_node',
             output='screen'),
    ])
