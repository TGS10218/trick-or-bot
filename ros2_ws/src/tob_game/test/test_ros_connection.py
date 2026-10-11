"""별도 ROS 노드에서 서비스와 DDS 토픽, 정지된 모의 시계를 검증한다."""

import json
import time

import pytest

rclpy = pytest.importorskip('rclpy', reason='ROS 환경이 없어 통신 시험을 생략합니다')
pytest.importorskip('tob_interfaces.msg', reason='인터페이스 빌드가 필요합니다')
pytest.importorskip('rosgraph_msgs.msg', reason='모의 시계 메시지가 필요합니다')
from geometry_msgs.msg import PoseStamped  # noqa: E402, I100
from rclpy.context import Context  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from rosgraph_msgs.msg import Clock  # noqa: E402
from tob_game.game_manager_node import GameManagerNode, state_qos  # noqa: E402
from tob_interfaces.msg import GameEvent, GameState, SafetyState  # noqa: E402
from tob_interfaces.srv import GameCommand  # noqa: E402


def spin_until(executor, predicate, timeout=5.0):
    """실제 DDS 응답을 제한시간 안에서 기다린다."""
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        executor.spin_once(timeout_sec=0.01)
    assert predicate(), 'ROS 통신 응답이 제한시간 안에 도착하지 않았습니다'


def test_service_topics_and_frozen_ros_clock(fixture_path, tmp_path):
    """외부 노드의 명령과 입력으로 시작·정지·재개·종료·초기화를 확인한다."""
    context = Context()
    rclpy.init(context=context)
    manager = GameManagerNode(context=context, parameter_overrides=[
        Parameter('level_path', value=str(fixture_path)),
        Parameter('result_log_path', value=str(tmp_path / 'dds.jsonl')),
        Parameter('use_sim_time', value=True),
    ])
    client_node = Node('tob_game_test_client', context=context)
    executor = SingleThreadedExecutor(context=context)
    executor.add_node(manager)
    executor.add_node(client_node)
    states, events = [], []
    client_node.create_subscription(GameState, '/tob/game/state', states.append, state_qos())
    client_node.create_subscription(GameEvent, '/tob/game/event', events.append, state_qos(10))
    client = client_node.create_client(GameCommand, '/tob/game/command')
    clock_pub = client_node.create_publisher(Clock, '/clock', state_qos())
    poses = {r: client_node.create_publisher(PoseStamped, f'/tob/{r}/pose', state_qos())
             for r in ('pumpkin', 'boo')}
    safety = {r: client_node.create_publisher(SafetyState, f'/tob/{r}/safety', state_qos())
              for r in ('pumpkin', 'boo')}

    def clock_at(nanoseconds):
        msg = Clock()
        msg.clock.sec, msg.clock.nanosec = divmod(nanoseconds, 1_000_000_000)
        clock_pub.publish(msg)
        spin_until(executor, lambda: manager.get_clock().now().nanoseconds == nanoseconds)

    def inputs(x=4.0):
        for robot in ('pumpkin', 'boo'):
            pose = PoseStamped()
            pose.header.stamp = manager.get_clock().now().to_msg()
            pose.header.frame_id = 'map'
            pose.pose.position.x = x
            poses[robot].publish(pose)
            state = SafetyState(robot_id=robot, motion_allowed=True, valid_for_s=0.5)
            state.header.stamp = pose.header.stamp
            safety[robot].publish(state)
        stamp = manager.get_clock().now().nanoseconds
        spin_until(executor, lambda: all(manager._watermarks.get(key) == stamp for key in
                   ('pumpkin_pose', 'boo_pose', 'pumpkin_safety', 'boo_safety')))

    def command(value, round_id=''):
        request = GameCommand.Request(command=value, level=1, round_id=round_id)
        future = client.call_async(request)
        spin_until(executor, future.done)
        response = future.result()
        assert response.accepted, response.message
        return response

    try:
        spin_until(executor, client.service_is_ready)
        spin_until(executor, lambda: clock_pub.get_subscription_count() >= 1)
        spin_until(executor, lambda: all(p.get_subscription_count() for p in poses.values()))
        spin_until(executor, lambda: all(p.get_subscription_count() for p in safety.values()))
        clock_at(100_000_000_000)
        inputs()
        response = command(GameCommand.Request.START)
        round_id = response.round_id
        assert response.phase == GameState.RUNNING and round_id
        spin_until(executor, lambda: any(s.round_id == round_id for s in states))
        command(GameCommand.Request.PAUSE, round_id)
        count = len(states)
        spin_until(executor, lambda: len(states) >= count + 3)
        assert states[-1].phase == GameState.PAUSED and states[-1].elapsed_s == 0.0
        clock_at(100_100_000_000)
        inputs()
        command(GameCommand.Request.RESUME, round_id)
        clock_at(100_200_000_000)
        inputs(x=0.0)
        spin_until(executor, lambda: any(e.candy_id == 'c1' for e in events))
        clock_at(100_300_000_000)
        inputs(x=1.0)
        spin_until(executor, lambda: any(e.event_type == GameEvent.CLEARED for e in events))
        count = len(states)
        spin_until(executor, lambda: len(states) >= count + 3)
        assert states[-1].phase == GameState.CLEARED
        assert states[-1].exit_enabled and states[-1].collected_candy_ids == ['c1', 'c2']
        assert sum(e.event_type == GameEvent.CLEARED for e in events) == 1
        results = (tmp_path / 'dds.jsonl').read_text().splitlines()
        assert len(results) == 1 and json.loads(results[0])['round_id'] == round_id
        response = command(GameCommand.Request.RESET, round_id)
        assert response.phase == GameState.READY and response.round_id == ''
        spin_until(executor, lambda: states[-1].phase == GameState.READY)
    finally:
        executor.shutdown()
        manager.destroy_node()
        client_node.destroy_node()
        context.shutdown()
