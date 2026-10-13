"""Cloak's real control boundary: raw observations and fake Nav2 actions, no robot nodes."""

from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('tob_interfaces')
from rclpy.time import Time
from rclpy.clock import ClockType
from tob_interfaces.msg import GameEvent, GameState, TargetObservation

from tob_control.boo_controller_node import BooControllerNode
from tob_control.boo_fsm import Behavior
from tob_control.capture_monitor import CaptureMonitor, CaptureRule
from tob_control.nav2_client import Nav2Client, Nav2State
from test_hourglass_freeze import controller


def cloak_controller():
    node, clock = controller()
    node.get_clock = lambda: SimpleNamespace(
        now=lambda: Time(nanoseconds=clock.ns, clock_type=ClockType.ROS_TIME))
    node._game_rx = node._last_tick = node._last_send = node.get_clock().now()
    node._cloak_active = node._cloak_blocks_webcams = False
    node._observations_after_cloak = None
    node._obs = node._obs_rx = None
    node._round_start = Time(nanoseconds=1, clock_type=ClockType.ROS_TIME)
    node._sources = ['boo_camera']
    node._frame = 'map'
    node._obs_timeout = 0.5
    node._cap = CaptureMonitor(CaptureRule())
    node._cap_enabled = True
    node._cap_hold_wait = node._cap_last_report = None
    node._report_s, node._hit_grace = 1.0, 1.5
    node._min_standoff, node._creep_after, node._creep_step = 0.64, 1.0, 0.01
    node._amcl_xy = (0.0, 0.0)
    node._seen_point = BooControllerNode._seen_point.__get__(node)
    node._capture_tick = BooControllerNode._capture_tick.__get__(node)
    node._nav.busy = node._gesture.active = False
    return node, clock


def state(node, active, frozen=False, phase=GameState.RUNNING):
    node._on_game(SimpleNamespace(round_id='round-a', phase=phase, boo_frozen=frozen,
                                 pumpkin_cloaked=active, cloak_blocks_webcams=True))


def observe(node, clock, xy=(8.0, 9.0), stamp_ns=None, source='boo_camera'):
    msg = TargetObservation()
    msg.source, msg.detected, msg.map_valid = source, True, True
    msg.header.stamp = Time(nanoseconds=clock.ns if stamp_ns is None else stamp_ns).to_msg()
    msg.target_position.header.frame_id = 'map'
    msg.target_position.header.stamp = msg.header.stamp
    msg.target_position.point.x, msg.target_position.point.y = xy
    msg.distance_m = 0.5
    node._on_obs(msg)


def chase(node):
    node._fsm.behavior = Behavior.CHASE
    node._fsm.last_seen = node._last_target = (2.0, 3.0)
    node._fsm.suspicion = 1.0
    node._nav.busy = True


def test_cloak_abandons_chase_resets_hold_and_searches_only_pre_cloak_position():
    node, clock = cloak_controller()
    chase(node)
    node._cap.update(0, True, 0.5)
    node._cap.update(1, True, 0.5)
    state(node, True)
    state(node, True)
    assert node._nav.abandoned == 1
    assert node._cap._hold_ns == 0 and not node._cap._started
    assert node._fsm.suspicion == 0
    for index in range(1, 21):
        clock.ns += 100_000_000
        state(node, True)
        observe(node, clock, xy=(8.0 + index, 9.0))
        node._tick()
        assert node._seen_point() is None
        assert node._fsm.last_seen == (2.0, 3.0)
        assert not node._cap._hold_ns and not node._cap._started
    assert node._fsm.behavior == Behavior.SEARCH
    assert node.sent == [(2.0, 3.0)]
    assert node._moving_enabled, 'cloak is target loss, not a whole-Boo freeze'
    assert not any(node.published), 'blocked direct detection never reports visible'


def test_cloak_does_not_undo_confirmed_hit_cooldown():
    node, _ = cloak_controller()
    node._cap.confirm_hit()
    cooldown = node._cap._cooldown_ns
    state(node, True)
    assert node._cap._cooldown_ns == cooldown


@pytest.mark.parametrize('behavior', [Behavior.PATROL, Behavior.SUSPECT])
def test_cloak_clears_suspicion_but_patrol_continues(behavior):
    node, clock = cloak_controller()
    node._fsm.behavior = behavior
    node._fsm.suspicion = 0.9
    state(node, True)
    clock.ns += 100_000_000
    observe(node, clock)
    node._tick()
    assert node._fsm.behavior == Behavior.PATROL
    assert node._fsm.suspicion == 0
    assert node.sent == [(2.0, 3.0)]


def test_cloak_preserves_existing_search_look_instead_of_freezing_it():
    node, clock = cloak_controller()
    node._fsm.behavior = Behavior.SEARCH
    node._fsm.last_seen = (2.0, 3.0)
    node._gesture.active = True
    state(node, True)
    assert node._gesture.canceled == 0
    clock.ns += 100_000_000
    node._tick()
    assert node._fsm._state_s == pytest.approx(0.1)


@pytest.mark.parametrize('bad_stamp', ['before', 'equal', 'zero', 'future'])
def test_expiry_rejects_queued_unstamped_and_future_frames_then_accepts_fresh(bad_stamp):
    node, clock = cloak_controller()
    state(node, True)
    clock.ns += 5_000_000_000
    observe(node, clock)
    state(node, False)
    assert node._obs is None, 'the last blocked frame is dropped on release'
    release = clock.ns
    clock.ns += 100_000_000
    stamps = {'before': release - 1, 'equal': release, 'zero': 0,
              'future': clock.ns + 1_000_000_000}
    observe(node, clock, stamp_ns=stamps[bad_stamp])
    assert node._seen_point() is None
    observe(node, clock)
    assert node._seen_point() == (8.0, 9.0)
    node._obs_rx = Time(nanoseconds=release, clock_type=ClockType.ROS_TIME)
    assert node._seen_point() is None, 'source stamp and receipt both must be new'


def test_source_policy_is_separate_from_the_direct_observation_allowlist():
    node, clock = cloak_controller()
    state(node, True)
    for source in ['boo_camera', 'webcam_1', 'webcam_2']:
        observe(node, clock, source=source)
        assert node._seen_point() is None
        assert node._cloak_blocks_source(source)
    node._cloak_blocks_webcams = False
    assert node._cloak_blocks_source('boo_camera')
    assert not node._cloak_blocks_source('webcam_1')
    clock.ns += 5_000_000_000
    state(node, False)
    clock.ns += 100_000_000
    observe(node, clock, source='webcam_1')
    assert node._seen_point() is None, 'cloak must not invent fixed-camera tracking support'
    observe(node, clock)
    assert node._seen_point() == (8.0, 9.0)


@pytest.mark.parametrize('target_stamp', ['before', 'equal', 'zero', 'future'])
def test_new_detector_envelope_cannot_reuse_cloak_era_localized_target(target_stamp):
    node, clock = cloak_controller()
    state(node, True)
    clock.ns += 5_000_000_000
    state(node, False)
    release = clock.ns
    clock.ns += 100_000_000
    observe(node, clock)
    stamps = {'before': release - 1, 'equal': release, 'zero': 0,
              'future': clock.ns + 1_000_000_000}
    node._obs.target_position.header.stamp = Time(nanoseconds=stamps[target_stamp]).to_msg()
    assert node._seen_point() is None
    clock.ns += 100_000_000
    observe(node, clock)
    assert node._seen_point() == (8.0, 9.0)


@pytest.mark.parametrize('cloak_first', [False, True])
def test_freeze_and_cloak_overlap_never_replay_the_old_direct_chase(cloak_first):
    node, clock = cloak_controller()
    chase(node)
    state(node, cloak_first, frozen=not cloak_first)
    state(node, True, frozen=True)
    before = dict(node._fsm.__dict__)
    clock.ns += 1_000_000_000
    observe(node, clock)
    node._tick()
    assert node._fsm.__dict__ == before
    assert not node.sent
    # Hourglass expires first; only the pre-cloak position may later be searched.
    state(node, True, frozen=False)
    clock.ns += 100_000_000
    node._tick()
    assert not node.sent, 'no pre-cloak CHASE restoration on freeze release'
    for _ in range(11):
        clock.ns += 100_000_000
        state(node, True)
        observe(node, clock, xy=(9.0, 9.0))
        node._tick()
    assert node.sent == [(2.0, 3.0)]


def test_cloak_expiring_first_cannot_release_hourglass_motion():
    node, clock = cloak_controller()
    chase(node)
    state(node, True, frozen=True)
    state(node, False, frozen=True)
    clock.ns += 100_000_000
    observe(node, clock)
    node._tick()
    assert not node.sent and not node._moving_enabled
    assert node._hourglass_active


@pytest.mark.parametrize('phase', [GameState.PAUSED, GameState.READY, GameState.CLEARED, GameState.FAILED])
def test_effect_release_cannot_move_an_inactive_or_finished_round(phase):
    node, clock = cloak_controller()
    chase(node)
    state(node, True, frozen=True)
    state(node, False, frozen=False, phase=phase)
    clock.ns += 100_000_000
    observe(node, clock)
    node._tick()
    assert node._fsm.behavior == Behavior.IDLE
    assert not node.sent and not node.looks and not node._moving_enabled


@pytest.mark.parametrize('gate', ['_motion_allowed', '_pose_ready'])
def test_cloak_release_cannot_override_safety_or_localization_gate(gate):
    node, clock = cloak_controller()
    state(node, True)
    setattr(node, gate, lambda: False)
    state(node, False)
    clock.ns += 100_000_000
    observe(node, clock)
    node._tick()
    assert not node.sent and not node._moving_enabled


def test_cloak_abandon_discards_late_pending_navigation_response_and_result():
    node, _ = cloak_controller()
    chase(node)
    nav = object.__new__(Nav2Client)
    nav._token, nav._state, nav._handle = 9, Nav2State.PENDING, None
    nav._remaining_m, nav._current_pose, nav._cancel_requested = 2.0, None, False
    node._nav = nav
    state(node, True)
    canceled = []
    handle = SimpleNamespace(accepted=True, cancel_goal_async=lambda: canceled.append(True))
    nav._on_response(9, SimpleNamespace(result=lambda: handle))
    nav._on_done(9, SimpleNamespace(result=lambda: pytest.fail('old chase result consumed')))
    assert canceled == [True]
    assert nav.state == Nav2State.IDLE
    assert node._fsm.behavior == Behavior.CHASE
    assert not node._fsm._arrived


def test_new_round_clears_effect_memory_and_old_observations():
    node, clock = cloak_controller()
    chase(node)
    state(node, True, frozen=True)
    old_stamp = clock.ns
    clock.ns += 10_000_000_000
    msg = SimpleNamespace(round_id='round-b', phase=GameState.READY,
                          boo_frozen=False, pumpkin_cloaked=False, cloak_blocks_webcams=False)
    for _ in range(node._round_confirm):
        node._on_game(msg)
    assert node._round_id == 'round-b'
    assert not node._cloak_active and not node._hourglass_active
    assert node._frozen_target is None and node._fsm.last_seen is None
    observe(node, clock, stamp_ns=old_stamp)
    assert node._seen_point() is None
    node._tick()
    assert not node.sent and not node._moving_enabled


def test_old_round_hit_cannot_rearm_gesture_or_capture_cooldown():
    node, _ = cloak_controller()
    node._shake_rad = [0.1, -0.1]
    event = GameEvent(round_id='previous-round', event_type=GameEvent.HIT)
    node._on_event(event)
    assert not node._shake_pending and node._cap._cooldown_ns == 0


def test_confirmed_pre_cloak_hit_may_keep_cooldown_but_cannot_restart_spin():
    node, _ = cloak_controller()
    state(node, True)
    node._shake_rad = [0.1, -0.1]
    event = GameEvent(round_id='round-a', event_type=GameEvent.HIT)
    node._on_event(event)
    assert node._cap._cooldown_ns > 0
    assert not node._shake_pending
