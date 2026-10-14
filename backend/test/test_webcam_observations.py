"""Fixed-camera display input: no ROS process, camera or robot is started."""
# 웹캠 존 id는 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14 레벨 YAML 변경).
# 옛 id: webcam-3-2(오른쪽 아래) → webcam1, webcam-2-1(왼쪽 중간) → webcam2.
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend.app.bridge.webcam_observations import WebcamObservationCache


CONFIG = {
    'timeout_s': .5, 'future_tolerance_s': .05,
    'cameras': [
        {'source': 'webcam1', 'topic': '/tob/webcam1/perception/pumpkin_detection',
         'expected_frame': 'webcam1_camera_frame', 'zone_id': 'webcam1'},
        {'source': 'webcam2', 'topic': '/tob/webcam2/perception/pumpkin_detection',
         'expected_frame': 'webcam2_camera_frame', 'zone_id': 'webcam2'},
    ],
}


def stamp(seconds):
    sec, nano = divmod(round(seconds * 1e9), 10**9)
    return SimpleNamespace(sec=sec, nanosec=nano)


def observation(source, seconds, *, detected=True, frame=None, map_valid=False):
    return SimpleNamespace(
        source=source, detected=detected, map_valid=map_valid,
        header=SimpleNamespace(stamp=stamp(seconds), frame_id=frame or f'{source}_camera_frame'),
        target_position=SimpleNamespace(header=SimpleNamespace(stamp=stamp(seconds), frame_id='map'),
                                        point=SimpleNamespace(x=1., y=2., z=0.)))


@pytest.fixture
def cache_clock():
    clock = SimpleNamespace(ros=10., mono=100.)
    cache = WebcamObservationCache(deepcopy(CONFIG), lambda: round(clock.ros * 1e9),
                                   monotonic=lambda: clock.mono)
    return cache, clock


def test_explicit_camera_mapping_and_map_invalid_still_detects(cache_clock):
    cache, clock = cache_clock
    clock.ros = 10.1
    assert cache.receive('webcam1', observation('webcam1', clock.ros))
    state = cache.snapshot()
    assert state['webcam1'] == {'id': 'webcam1', 'source': 'webcam1',
                                  'detected': True, 'target': None}
    assert not state['webcam2']['detected']
    assert cache.receive('webcam2', observation('webcam2', clock.ros))
    clock.ros = 10.2
    assert cache.receive('webcam1', observation('webcam1', clock.ros, detected=False))
    assert not cache.snapshot()['webcam1']['detected']
    assert cache.snapshot()['webcam2']['detected']


def test_each_camera_timeout_independent_and_requires_both_clocks(cache_clock):
    cache, clock = cache_clock
    clock.ros, clock.mono = 10.1, 100.1
    cache.receive('webcam1', observation('webcam1', clock.ros))
    clock.ros, clock.mono = 10.4, 100.4
    cache.receive('webcam2', observation('webcam2', clock.ros))
    clock.ros, clock.mono = 10.65, 100.65
    assert not cache.snapshot()['webcam1']['detected']
    assert cache.snapshot()['webcam2']['detected']
    # ROS time stalls, but monotonic still expires the surviving camera.
    clock.mono = 101.0
    assert not any(value['detected'] for value in cache.snapshot().values())
    clock.ros, clock.mono = 11., 101.1
    cache.receive('webcam1', observation('webcam1', 10.6))
    assert cache.snapshot()['webcam1']['detected']
    # Receipt is recent, but an already old original capture expires first.
    clock.ros, clock.mono = 11.11, 101.2
    assert not cache.snapshot()['webcam1']['detected']


@pytest.mark.parametrize('kind', ['source', 'frame', 'zero', 'negative', 'nanosec', 'future', 'old', 'detected'])
def test_invalid_input_never_lights_or_erases_other_camera(cache_clock, kind):
    cache, clock = cache_clock
    clock.ros = 10.1
    cache.receive('webcam2', observation('webcam2', clock.ros))
    msg = observation('webcam1', clock.ros)
    if kind == 'source':
        msg.source = 'unknown-camera'
    elif kind == 'frame':
        msg.header.frame_id = 'different_frame'
    elif kind == 'zero':
        msg.header.stamp = stamp(0)
    elif kind == 'negative':
        msg.header.stamp.sec = -1
    elif kind == 'nanosec':
        msg.header.stamp.nanosec = 1_000_000_000
    elif kind == 'future':
        msg.header.stamp = stamp(10.2)
    elif kind == 'old':
        msg.header.stamp = stamp(9.5)
    else:
        msg.detected = 'true'
    assert not cache.receive('webcam1', msg)
    assert not cache.snapshot()['webcam1']['detected']
    assert cache.snapshot()['webcam2']['detected']


def test_duplicates_and_reverse_order_do_not_refresh_or_replace(cache_clock):
    cache, clock = cache_clock
    clock.ros, clock.mono = 10.1, 100.1
    positive = observation('webcam1', clock.ros)
    assert cache.receive('webcam1', positive)
    clock.ros, clock.mono = 10.3, 100.5
    assert not cache.receive('webcam1', observation('webcam1', 10.1, detected=False))
    assert not cache.receive('webcam1', observation('webcam1', 10.05, detected=False))
    assert cache.snapshot()['webcam1']['detected']
    assert not cache.receive('webcam1', positive)
    clock.mono = 100.61
    assert not cache.snapshot()['webcam1']['detected']
    assert cache.receive('webcam1', observation('webcam1', 10.3, detected=False))
    assert not cache.receive('webcam1', positive)
    assert not cache.snapshot()['webcam1']['detected']


def test_reset_requires_new_capture_not_just_new_receipt(cache_clock):
    cache, clock = cache_clock
    clock.ros = 10.1
    cache.receive('webcam1', observation('webcam1', 10.1))
    clock.ros = 10.2
    cache.reset()
    assert not cache.snapshot()['webcam1']['detected']
    clock.ros = 10.3
    assert not cache.receive('webcam1', observation('webcam1', 10.2))
    assert not cache.receive('webcam1', observation('webcam1', 10.15))
    assert cache.receive('webcam1', observation('webcam1', 10.3))
    # A slightly future-dated old packet cannot replay after reset either.
    clock.ros = 10.4
    packet = observation('webcam1', 10.44)
    assert cache.receive('webcam1', packet)
    cache.reset()
    assert not cache.receive('webcam1', packet)
    assert not cache.snapshot()['webcam1']['detected']


def test_sim_time_rollback_clears_and_recovers_from_new_epoch(cache_clock):
    cache, clock = cache_clock
    clock.ros = 10.1
    cache.receive('webcam1', observation('webcam1', 10.1))
    clock.ros = 1.
    assert not cache.snapshot()['webcam1']['detected']
    assert not cache.receive('webcam1', observation('webcam1', 10.1))
    clock.ros = 1.1
    assert cache.receive('webcam1', observation('webcam1', 1.1))
    assert cache.snapshot()['webcam1']['detected']


def test_map_target_is_optional_validated_and_snapshot_is_isolated(cache_clock):
    cache, clock = cache_clock
    clock.ros = 10.1
    msg = observation('webcam1', clock.ros, map_valid=True)
    cache.receive('webcam1', msg)
    state = cache.snapshot()
    assert state['webcam1']['target'] == {'x': 1., 'y': 2.}
    state['webcam1']['target']['x'] = 999
    msg.target_position.point.x = 888
    assert cache.snapshot()['webcam1']['target']['x'] == 1.
    clock.ros = 10.2
    msg = observation('webcam1', clock.ros, map_valid=True)
    msg.target_position.point.x = float('nan')
    cache.receive('webcam1', msg)
    assert cache.snapshot()['webcam1']['detected']
    assert cache.snapshot()['webcam1']['target'] is None


def test_threaded_reads_and_receipts_produce_consistent_snapshots(cache_clock):
    cache, clock = cache_clock
    clock.ros = 10.1
    def publish(source):
        for _ in range(100):
            cache.receive(source, observation(source, 10.1))
            state = cache.snapshot()
            assert set(state) == {'webcam1', 'webcam2'}
            assert all(entry['target'] is None for entry in state.values())
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(publish, ['webcam1', 'webcam2']))
    assert all(entry['detected'] for entry in cache.snapshot().values())


def test_absent_and_unmapped_config_is_disabled():
    for config in [None, {}, {'cameras': [{**CONFIG['cameras'][0], 'zone_id': None}]}]:
        cache = WebcamObservationCache(config, lambda: 10**10)
        assert cache.bindings == {}
        assert cache.snapshot() == {}


@pytest.mark.parametrize('change', ['timeout', 'future', 'duplicate-source', 'duplicate-zone', 'missing-frame'])
def test_bad_mapping_and_timing_configuration_is_rejected(change):
    config = deepcopy(CONFIG)
    if change == 'timeout':
        config['timeout_s'] = float('nan')
    elif change == 'future':
        config['future_tolerance_s'] = -.1
    elif change == 'duplicate-source':
        config['cameras'][1]['source'] = 'webcam1'
    elif change == 'duplicate-zone':
        config['cameras'][1]['zone_id'] = 'webcam1'
    else:
        del config['cameras'][0]['expected_frame']
    with pytest.raises(ValueError):
        WebcamObservationCache(config, lambda: 10**10)
