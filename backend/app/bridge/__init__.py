# 브리지 선택: MOCK=1 이면 MockBridge(가짜 로봇), 아니면 RosBridge(실제 ROS 2)를 만든다.

from .base import Bridge


def create_bridge(mock: bool, level: dict) -> Bridge:
    if mock:
        from .mock_bridge import MockBridge
        return MockBridge(level)
    from .ros_bridge import RosBridge
    return RosBridge()
