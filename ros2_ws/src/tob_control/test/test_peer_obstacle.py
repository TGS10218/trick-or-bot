"""peer_obstacle_node의 순수 계산(점 고리 만들기, 고리를 낼 때인지 판단)을 시험한다."""
import math

from tob_control.peer_obstacle_node import ring_points, should_publish_ring

RUNNING = 1


def test_고리의_모든_점은_중심에서_반지름만큼_떨어져_있다():
    pts = ring_points(-3.0, 0.3, 0.26, 36)
    assert len(pts) == 36
    for x, y, z in pts:
        assert abs(math.hypot(x + 3.0, y - 0.3) - 0.26) < 1e-9
        assert z == 0.19      # 라이다 면 높이(0.193 m)와 맞춘다


def test_점_사이_간격이_비용_지도_칸보다_촘촘하다():
    pts = ring_points(0.0, 0.0, 0.26, 36)
    gap = math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1])
    assert gap < 0.06          # 비용 지도 해상도 0.06 m


def test_점이_너무_적으면_3개로_한다():
    assert len(ring_points(0.0, 0.0, 0.2, 0)) == 3


def test_게임이_진행_중이면_고리를_내지_않는다():
    assert not should_publish_ring(RUNNING, 0.1, 2.0, RUNNING)


def test_게임이_진행_중이_아니면_고리를_낸다():
    for phase in (0, 2, 3, 4):      # READY, PAUSED, CLEARED, FAILED
        assert should_publish_ring(phase, 0.1, 2.0, RUNNING)


def test_게임_상태를_못_받았거나_낡았으면_게임_밖으로_보고_고리를_낸다():
    assert should_publish_ring(None, float('inf'), 2.0, RUNNING)
    assert should_publish_ring(RUNNING, 5.0, 2.0, RUNNING)
