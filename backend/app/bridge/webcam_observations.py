"""Small, ROS-independent cache for raw fixed-camera UI observations.

This is a display input, not a target localizer or a game detection policy.
ROS callbacks write here; asyncio readers receive isolated, expiring snapshots.
"""
from dataclasses import dataclass
import math
import threading
import time


@dataclass(frozen=True)
class WebcamBinding:
    source: str
    topic: str
    expected_frame: str
    zone_id: str


def _duration(config, key, default, *, allow_zero=False):
    value = config.get(key, default)
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0 or (not allow_zero and value == 0)):
        raise ValueError(f"webcam_ui.{key} must be a finite {'non-negative' if allow_zero else 'positive'} number")
    return float(value)


def _stamp_ns(stamp):
    sec, nano = getattr(stamp, 'sec', None), getattr(stamp, 'nanosec', None)
    if (type(sec) is not int or type(nano) is not int or sec < 0
            or not 0 <= nano < 1_000_000_000):
        return None
    value = sec * 1_000_000_000 + nano
    return value if value > 0 else None


class WebcamObservationCache:
    def __init__(self, config, ros_now_ns, *, monotonic=time.monotonic, map_frame='map'):
        config = config or {}
        if not isinstance(config, dict):
            raise ValueError('webcam_ui must be a mapping')
        self.timeout_s = _duration(config, 'timeout_s', .5)
        self.future_tolerance_s = _duration(config, 'future_tolerance_s', .05, allow_zero=True)
        self._timeout_ns = round(self.timeout_s * 1e9)
        self._future_ns = round(self.future_tolerance_s * 1e9)
        self._map_frame = map_frame
        self.bindings = {}
        cameras = config.get('cameras', [])
        if not isinstance(cameras, list):
            raise ValueError('webcam_ui.cameras must be a list')
        topics, zones = set(), set()
        for camera in cameras:
            if not isinstance(camera, dict):
                raise ValueError('Each webcam_ui camera must be a mapping')
            if camera.get('zone_id') in (None, ''):
                continue  # Physical camera-to-zone correspondence is deliberately unconfirmed.
            values = {key: camera.get(key) for key in ('source', 'topic', 'expected_frame', 'zone_id')}
            if any(not isinstance(value, str) or not value.strip() or value != value.strip()
                   for value in values.values()):
                raise ValueError('Mapped webcams require source, topic, expected_frame and zone_id')
            binding = WebcamBinding(**values)
            if binding.source in self.bindings or binding.topic in topics or binding.zone_id in zones:
                raise ValueError('Mapped webcam sources, topics and zone IDs must each be unique')
            self.bindings[binding.source] = binding
            topics.add(binding.topic)
            zones.add(binding.zone_id)
        self._ros_now_ns, self._monotonic = ros_now_ns, monotonic
        self._lock = threading.Lock()
        self._records, self._last_stamps = {}, {}
        self._last_ros_ns = self._last_mono = None
        self._after_ns = 0
        self.reset()

    def _times_locked(self):
        # Read clocks INSIDE the lock, so concurrent readers do not look like a
        # clock rollback merely because they acquired the lock in another order.
        now, mono = self._ros_now_ns(), self._monotonic()
        if (type(now) is not int or now <= 0 or not math.isfinite(mono)
                or (self._last_ros_ns is not None and now < self._last_ros_ns)
                or (self._last_mono is not None and mono < self._last_mono)):
            self._records.clear()
            self._last_stamps.clear()
            self._after_ns = now if type(now) is int and now > 0 else 0
            self._last_ros_ns = now if type(now) is int else None
            self._last_mono = mono if math.isfinite(mono) else None
            return None  # Sim-time restart/rollback: fail closed for this read/receipt.
        self._last_ros_ns, self._last_mono = now, mono
        return now, mono

    def reset(self):
        """Drop records and require a capture strictly after this boundary.

        Keep sequence high-water marks unless the clock rolled back: even a
        slightly future-dated duplicate must not replay after a lifecycle reset.
        """
        with self._lock:
            times = self._times_locked()
            self._records.clear()
            if times is not None:
                self._after_ns = times[0]

    def _fresh_stamp(self, stamp, now):
        return stamp is not None and -self._future_ns <= now - stamp <= self._timeout_ns

    def _target(self, msg, now):
        if not getattr(msg, 'map_valid', False):
            return None
        target = getattr(msg, 'target_position', None)
        header, point = getattr(target, 'header', None), getattr(target, 'point', None)
        if (getattr(header, 'frame_id', None) != self._map_frame
                or not self._fresh_stamp(_stamp_ns(getattr(header, 'stamp', None)), now)):
            return None
        x, y = getattr(point, 'x', None), getattr(point, 'y', None)
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) for value in (x, y)):
            return None
        return {'x': float(x), 'y': float(y)}

    def receive(self, source, msg):
        """Return whether a raw message was accepted; invalid input changes no camera."""
        binding = self.bindings.get(source)
        header = getattr(msg, 'header', None)
        if (binding is None or getattr(msg, 'source', None) != binding.source
                or getattr(header, 'frame_id', None) != binding.expected_frame
                or type(getattr(msg, 'detected', None)) is not bool):
            return False
        stamp = _stamp_ns(getattr(header, 'stamp', None))
        with self._lock:
            times = self._times_locked()
            if times is None:
                return False
            now, mono = times
            if (not self._fresh_stamp(stamp, now) or stamp <= self._after_ns
                    or stamp <= self._last_stamps.get(source, 0)):
                return False
            self._last_stamps[source] = stamp
            self._records[source] = (stamp, mono, msg.detected,
                                     self._target(msg, now) if msg.detected else None)
            return True

    def snapshot(self):
        with self._lock:
            times = self._times_locked()
            result = {}
            for source, binding in self.bindings.items():
                record = self._records.get(source)
                detected, target = False, None
                if times is not None and record is not None:
                    now, mono = times
                    stamp, received, raw_detected, raw_target = record
                    if self._fresh_stamp(stamp, now) and 0 <= mono - received <= self.timeout_s:
                        detected = raw_detected
                        target = dict(raw_target) if raw_target is not None else None
                result[binding.zone_id] = {'id': binding.zone_id, 'source': source,
                                           'detected': detected, 'target': target}
            return result
