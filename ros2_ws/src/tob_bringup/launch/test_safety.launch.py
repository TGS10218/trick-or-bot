# [역할]
# safety_supervisor 구현 전 실물·시뮬레이션 시험용으로 두 로봇의 이동 허가(SafetyState)를 발행한다.
# [주의]
# - 실제 안전 판단 없이 허가를 만든다. 사람이 로봇 옆에서 지켜볼 때만 실행하고 운용에 쓰지 않는다.
# - 이 launch를 끄면(Ctrl+C) 약 1초 안에 허가가 만료되어 Boo 이동이 멈추고 START·RESUME이 거절된다.
#   비상 정지 수단 중 하나로 쓸 수 있도록 다른 노드와 분리해 별도 터미널에서 실행한다.
# [범위]
# safety_supervisor_node가 구현되면 삭제한다.

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, LogInfo
from launch.substitutions import LaunchConfiguration


def _pub(robot):
    msg = (f'{{header: {{stamp: now}}, robot_id: {robot}, motion_allowed: true, '
           f'reason: test_safety.launch, valid_for_s: 1.0}}')
    return ExecuteProcess(
        cmd=['ros2', 'topic', 'pub', '-r', LaunchConfiguration('rate_hz'),
             f'/tob/{robot}/safety', 'tob_interfaces/msg/SafetyState', msg],
        output='log', name=f'test_safety_{robot}')


def generate_launch_description():
    return LaunchDescription([
        # game_manager는 0.5초 넘게 수신이 끊기면 만료로 본다
        DeclareLaunchArgument('rate_hz', default_value='10'),
        LogInfo(msg='[시험용] 실제 안전 판단 없이 pumpkin·boo 이동 허가를 발행합니다. '
                    '끄면(Ctrl+C) 허가가 만료됩니다.'),
        _pub('pumpkin'),
        _pub('boo'),
    ])
