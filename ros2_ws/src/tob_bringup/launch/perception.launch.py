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
# 탐지 노드와 해당 좌표 변환 노드를 함께 실행한다.
# [입력]
# 탐지 모델 설정, 웹캠 보정 파일, 카메라 연결, 웹캠 사용 여부, use_sim_time.
# [구현]
# 부우 탐지와 깊이 좌표 변환을 연결한다.
# 사용하는 웹캠에 대해서만 탐지와 호모그래피 변환을 실행한다.
# [실패 처리]
# 활성화한 카메라에 필요한 모델·보정 파일이 없으면 원인을 알린다.
# [범위]
# 카메라 드라이버가 이미 실행 중이면 중복 실행하지 않는다.
# [완료 기준]
# 관측 출처가 구분되고 사용하지 않는 웹캠 노드는 실행되지 않는다.
#
# [구현 메모]
# - Level 1은 웹캠을 쓰지 않으므로 Boo 카메라 탐지와 target_localizer만 실행한다.
# - target_localizer는 전용 YAML이 아직 없어 코드 초기값으로 실행한다.

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    detector_params = Path(get_package_share_directory('tob_perception')) / 'config/detectors.yaml'
    use_sim_time = {'use_sim_time': LaunchConfiguration('use_sim_time')}
    debug = LaunchConfiguration('debug')

    def detector(condition, extra):
        return Node(package='tob_perception', executable='boo_detector_node',
                    name='boo_detector_node', output='screen', arguments=extra,
                    parameters=[str(detector_params), use_sim_time], condition=condition)

    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('debug', default_value='false', choices=['true', 'false'],
                              description='박스를 그린 디버그 영상 발행'),
        detector(IfCondition(debug), ['--debug']),
        detector(UnlessCondition(debug), []),
        Node(package='tob_localization', executable='target_localizer_node',
             name='target_localizer_node', output='screen', parameters=[use_sim_time]),
    ])
