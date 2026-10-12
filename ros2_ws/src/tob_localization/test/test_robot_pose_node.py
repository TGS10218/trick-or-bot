"""Check pose composition, robot isolation, and invalid TF suppression."""

import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from geometry_msgs.msg import PoseStamped, TransformStamped

import pytest

import rclpy
from rclpy.node import Node
from rclpy.time import Time

from tf2_msgs.msg import TFMessage

from tob_localization.robot_pose_node import RobotPoseNode


CONFIG = Path(__file__).resolve().parents[1] / 'config' / 'amcl.yaml'


@pytest.fixture
def ros():
    """Keep all ROS entities local to a test session."""
    rclpy.init(args=[])
    yield
    rclpy.shutdown()


def make_node(namespace):
    """Use the exact YAML and remappings intended for separate processes."""
    original = Node.__init__

    def initialize(node, name):
        original(
            node, name, namespace=namespace, use_global_arguments=False,
            cli_args=[
                '--ros-args', '--params-file', str(CONFIG),
                '-r', f'/tf:=/{namespace}/tf',
                '-r', f'/tf_static:=/{namespace}/tf_static',
            ],
        )

    with patch.object(Node, '__init__', initialize):
        return RobotPoseNode()


def transform(parent, child, stamp_ns, x=0.0, y=0.0):
    """Build a finite, unit-rotation transform at a specified sample time."""
    result = TransformStamped()
    result.header.frame_id = parent
    result.child_frame_id = child
    result.header.stamp = Time(nanoseconds=stamp_ns).to_msg()
    result.transform.translation.x = x
    result.transform.translation.y = y
    result.transform.rotation.w = 1.0
    return result


def test_yaml_remappings_and_actual_tf_delivery_are_isolated(ros):
    """Verify each namespaced listener and output use the matching robot TF."""
    nodes = [make_node('robot1'), make_node('robot2')]
    sender = Node('pose_test_sender', use_global_arguments=False)
    receiver = Node('pose_test_receiver', use_global_arguments=False)
    received = [[], []]
    try:
        publishers = [
            sender.create_publisher(TFMessage, f'/robot{i}/tf', 10)
            for i in (1, 2)
        ]
        subscriptions = [
            receiver.create_subscription(
                PoseStamped, topic, received[index].append,
                nodes[index]._publisher.qos_profile,
            )
            for index, topic in enumerate(('/tob/boo/pose', '/tob/pumpkin/pose'))
        ]
        assert subscriptions
        assert nodes[0]._timer.timer_period_ns == 100_000_000
        for i, node in enumerate(nodes, 1):
            assert node._listener.tf_sub.topic_name == f'/robot{i}/tf'
            assert node._listener.tf_static_sub.topic_name == f'/robot{i}/tf_static'
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for node in nodes:
                rclpy.spin_once(node, timeout_sec=0.01)
            rclpy.spin_once(receiver, timeout_sec=0.01)
            if all(p.get_subscription_count() for p in publishers) and all(
                n._publisher.get_subscription_count() for n in nodes
            ):
                break
        stamp = sender.get_clock().now().nanoseconds
        for i, publisher in enumerate(publishers, 1):
            publisher.publish(TFMessage(transforms=[
                transform('map', 'odom', stamp, x=float(i * 10)),
                transform('odom', 'base_link', stamp, x=1.0, y=2.0),
            ]))
        deadline = time.monotonic() + 3
        while not all(received) and time.monotonic() < deadline:
            for node in nodes:
                rclpy.spin_once(node, timeout_sec=0.01)
            rclpy.spin_once(receiver, timeout_sec=0.01)
        assert all(received)
        for i, messages in enumerate(received, 1):
            assert messages[0].pose.position.x == i * 10 + 1
            assert messages[0].pose.position.y == 2
            assert messages[0].header.frame_id == 'map'
            assert messages[0].header.stamp == Time(nanoseconds=stamp).to_msg()
    finally:
        for node in nodes:
            node.destroy_node()
        sender.destroy_node()
        receiver.destroy_node()


def test_duplicate_missing_and_expired_tf_publish_nothing(ros):
    """Keep missing, repeated, and stale transforms from creating new poses."""
    node = make_node('robot1')
    try:
        publisher = MagicMock()
        node._publisher = publisher
        node._publish_pose()
        publisher.publish.assert_not_called()
        now = node.get_clock().now().nanoseconds
        node._buffer.set_transform(transform('map', 'odom', now, x=3.0), 'test')
        node._buffer.set_transform(transform('odom', 'base_link', now, y=4.0), 'test')
        node._publish_pose()
        assert publisher.publish.call_count == 1
        node._publish_pose()
        assert publisher.publish.call_count == 1
        with patch.object(node, 'get_clock') as clock:
            clock.return_value.now.return_value = Time(nanoseconds=now + 2_000_000_000)
            node._publish_pose()
        assert publisher.publish.call_count == 1
    finally:
        node.destroy_node()


@pytest.mark.parametrize('failure', ['future', 'nan', 'quaternion'])
def test_invalid_lookup_result_is_not_published(ros, failure):
    """Reject future samples, nonfinite positions, and invalid rotations."""
    node = make_node('robot1')
    try:
        result = transform('map', 'base_link', node.get_clock().now().nanoseconds)
        if failure == 'future':
            result.header.stamp.sec += 2
        elif failure == 'nan':
            result.transform.translation.x = float('nan')
        else:
            result.transform.rotation.w = 0.0
        with patch.object(node._buffer, 'lookup_transform', return_value=result):
            with patch.object(node._publisher, 'publish') as publish:
                node._publish_pose()
                publish.assert_not_called()
    finally:
        node.destroy_node()
