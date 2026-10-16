"""Hourglass controller boundaries, with no ROS nodes, DDS, or robot commands."""

from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')
from rclpy.time import Time
from tob_interfaces.msg import GameState

from tob_control.boo_controller_node import BooControllerNode
from tob_control.boo_fsm import Behavior, BooFsm, FsmConfig
from tob_control.nav2_client import Nav2Client, Nav2State


def controller():
    node = object.__new__(BooControllerNode)
    clock = SimpleNamespace(ns=1_000_000_000)
    node.get_clock = lambda: SimpleNamespace(now=lambda: Time(nanoseconds=clock.ns))
    node.get_logger = lambda: SimpleNamespace(info=lambda *_: None, warn=lambda *_: None)
    node._game = SimpleNamespace(phase=GameState.RUNNING, round_id='round-a', boo_frozen=False)
    node._round_id = 'round-a'
    node._round_cand = None
    node._round_cand_n = 0
    node._round_confirm = 3
    node._round_flap_warned = False
    node._game_rx = node._last_tick = Time(nanoseconds=clock.ns)
    node._game_timeout = 2
    node._need_game = True
    node._obs_stat = {'n': 0, 'det': 0, 'ok': 0, 'why': {}}
    node._obs_report_at = None
    node._boo_xy = node._boo_xy_rx = node._amcl_xy = None
    node._fsm = BooFsm(FsmConfig(), [(2.0, 3.0), (4.0, 5.0)])
    node._fsm.set_enabled(True)
    node._fsm.step(0, None)
    node._nav = SimpleNamespace(busy=True, abandoned=0)
    def abandon():
        node._nav.abandoned += 1
        node._nav.busy = False
    node._nav.abandon = abandon
    node._nav.cancel = lambda: setattr(node._nav, 'busy', False)
    node._gesture = SimpleNamespace(active=True, name='look', canceled=0)
    def cancel():
        node._gesture.canceled += 1
        node._gesture.active = False
    node._gesture.cancel = cancel
    node._hourglass_active = node._resume_after_freeze = False
    node._frozen_target = node._frozen_hold = node._frozen_behavior = None
    node._frozen_look = False
    node._look_pending = node._shake_pending = False
    node._moving_enabled = True
    node._last_target = (2.0, 3.0)
    node._last_send = Time(nanoseconds=clock.ns)
    node._hold = None
    node._prev_behavior = node._fsm.behavior
    node._standoff = node._standoff_now = 0.67
    node._cap_out_s = 0
    node._motion_allowed = node._pose_ready = lambda: True
    node._seen_point = lambda: None
    node._gesture_tick = node._check_standoff = lambda: None
    node.sent, node.looks, node.capture_ticks, node.published = [], [], [], []
    node._maybe_send = node.sent.append
    node._start_look = lambda: node.looks.append(True)
    node._capture_tick = lambda *args: node.capture_ticks.append(args)
    node._publish_state = node.published.append
    return node, clock


def receive(node, frozen, phase=GameState.RUNNING):
    node._on_game(SimpleNamespace(round_id='round-a', phase=phase, boo_frozen=frozen))


def test_server_freeze_cancels_navigation_and_spin_once_and_suspends_fsm():
    node, clock = controller()
    before = dict(node._fsm.__dict__)
    receive(node, True)
    receive(node, True)
    assert node._nav.abandoned == node._gesture.canceled == 1
    assert not node._nav.busy and not node._gesture.active
    for i in range(1, 101):
        clock.ns = 1_000_000_000 + i * 100_000_000
        node._tick()
    assert node._fsm.__dict__ == before
    assert not node.sent and not node.looks and not node.capture_ticks
    assert not node._moving_enabled
    receive(node, False)
    clock.ns += 100_000_000
    node._tick()
    assert node.sent == [(2.0, 3.0)]
    assert node._fsm._state_s == pytest.approx(0.1), 'frozen wall time never reaches FSM'


@pytest.mark.parametrize('phase', [GameState.READY, GameState.CLEARED, GameState.FAILED])
def test_effect_end_in_non_running_phase_never_resumes_motion(phase):
    node, clock = controller()
    receive(node, True)
    receive(node, False, phase)
    clock.ns += 100_000_000
    node._tick()
    assert not node.sent and not node.looks
    assert not node._moving_enabled
    assert node._fsm.behavior == Behavior.IDLE
    assert node._frozen_target is None


def test_user_pause_freezes_like_hourglass_and_resume_restores_state():
    # 웹 일시정지(PAUSED)는 모래시계처럼 동결한다: FSM 상태·의심 게이지가 그대로 남고, 재개(RUNNING)하면 이어서 간다
    node, clock = controller()
    node._fsm.suspicion = 0.4
    before = dict(node._fsm.__dict__)
    receive(node, False, GameState.PAUSED)
    for i in range(1, 51):
        clock.ns = 1_000_000_000 + i * 100_000_000
        node._tick()
    assert node._fsm.__dict__ == before and node._fsm.suspicion == 0.4
    assert not node.sent and not node._moving_enabled
    receive(node, False, GameState.RUNNING)
    clock.ns += 100_000_000
    node._tick()
    assert node.sent == [(2.0, 3.0)]
    assert node._fsm.suspicion == 0.4


def test_already_frozen_first_state_does_not_start_patrol_or_spin():
    node, clock = controller()
    node._round_id = None
    node._fsm.reset()
    node._nav.busy = False
    node._gesture.active = False
    receive(node, True)
    clock.ns += 100_000_000
    node._tick()
    assert node._fsm.behavior == Behavior.IDLE
    assert not node.sent and not node.looks


def test_interrupted_search_target_restarts_only_after_effect_end():
    node, clock = controller()
    node._fsm.behavior = Behavior.SEARCH
    node._fsm.last_seen = (2.0, 3.0)
    node._gesture.active = False
    receive(node, True)
    clock.ns += 500_000_000
    node._tick()
    receive(node, False)
    clock.ns += 100_000_000
    node._tick()
    assert node.sent == [(2.0, 3.0)]


@pytest.mark.parametrize('behavior', [Behavior.PATROL, Behavior.SUSPECT, Behavior.CHASE, Behavior.SEARCH])
def test_all_behaviors_keep_memory_and_timers_while_server_effect_is_active(behavior):
    node, clock = controller()
    node._fsm.behavior = behavior
    node._fsm.suspicion = 0.6
    node._fsm.last_seen = (1.0, 2.0)
    node._fsm._state_s = 0.5
    node._fsm._unseen_s = 0.2
    node._seen_point = lambda: (8.0, 9.0)
    before = dict(node._fsm.__dict__)
    receive(node, True)
    clock.ns += 30_000_000_000
    node._tick()
    assert node._fsm.__dict__ == before
    assert not node.sent and not node.looks
    # No control tick at all for the last part of the effect: ending it still
    # cannot leak frozen wall time into suspicion/search timers.
    clock.ns += 3_000_000_000
    receive(node, False)
    clock.ns += 100_000_000
    node._tick()
    assert node._fsm._state_s <= 0.6 + 1e-9


def test_freeze_abandon_rejects_late_goal_acceptance_and_result():
    nav = object.__new__(Nav2Client)
    nav._token = 7
    nav._state = Nav2State.PENDING
    nav._handle = None
    nav._remaining_m = 2
    nav._current_pose = object()
    nav._cancel_requested = False
    nav.abandon()
    canceled = []
    handle = SimpleNamespace(accepted=True, cancel_goal_async=lambda: canceled.append(True))
    nav._on_response(7, SimpleNamespace(result=lambda: handle))
    assert canceled == [True]
    assert nav.state == Nav2State.IDLE
    # Even a late success cannot deliver a result back to the FSM.
    nav._on_done(7, SimpleNamespace(result=lambda: pytest.fail('stale result was read')))
    assert nav.state == Nav2State.IDLE


@pytest.mark.parametrize('target_moved', [False, True])
def test_freeze_preserves_chase_standoff_until_the_observed_target_moves(target_moved):
    node, clock = controller()
    node._fsm.behavior = Behavior.CHASE
    node._fsm.last_seen = node._hold = (2.0, 3.0)
    node._gesture.active = False
    node._nav.busy = False
    node._nav.current_pose = None
    node._nav.server_ready = lambda: True
    node._nav.send_goal = lambda x, y, yaw: node.sent.append((x, y))
    node._update_dist = 0.2
    node._min_interval = 0.5
    node._last_fail = False
    node._maybe_send = BooControllerNode._maybe_send.__get__(node)
    receive(node, True)
    clock.ns += 10_000_000_000
    node._tick()
    observed = (3.0, 4.0) if target_moved else (2.0, 3.0)
    node._seen_point = lambda: observed
    receive(node, False)
    clock.ns += 100_000_000
    node._tick()
    if target_moved:
        assert node.sent == [observed]
        assert node._hold is None
    else:
        assert node.sent == []
        assert node._hold == observed
