"""Shared, server-owned treat progress and independent item effect clocks.

This module has no ROS, motion, perception, capture, or rendering dependencies.
Call only during RUNNING, using elapsed game time (which excludes PAUSED).
"""

import math


def new_state():
    return {'elapsed_s': 0.0, 'treat_ms': {}, 'inside': set(),
            'collected_items': [], 'freeze_remaining_s': 0.0, 'frozen_total_s': 0.0,
            'cloak_remaining_s': 0.0, 'cloak_blocks_webcams': False}


def treat_stage(elapsed_ms, hold_s):
    total = round(hold_s * 1000)
    return sum(elapsed_ms >= threshold for threshold in (total // 3, total * 2 // 3, total))


def timer_elapsed(state, active_elapsed_s=None):
    active = state['elapsed_s'] if active_elapsed_s is None else active_elapsed_s
    active_ns = round(active * 1e9)
    pending_ns = min(max(0, active_ns - round(state['elapsed_s'] * 1e9)),
                     round(state['freeze_remaining_s'] * 1e9))
    return max(0, active_ns - round(state['frozen_total_s'] * 1e9) - pending_ns) / 1e9


def advance(layout, state, elapsed_s, position, *, time_limit_s=math.inf):
    """Keep progress outside; cap once complete; collect an item ID only once."""
    delta_ms = max(0, round(elapsed_s * 1000) - round(state['elapsed_s'] * 1000))
    # Treat speech keeps its existing millisecond thresholds. The countdown and
    # effect share nanosecond arithmetic so uneven ticks cannot make a frozen
    # timer oscillate across a displayed whole-second boundary.
    delta_ns = max(0, round(elapsed_s * 1e9) - round(state['elapsed_s'] * 1e9))
    remaining_ns = round(state['freeze_remaining_s'] * 1e9)
    frozen_ns = min(delta_ns, remaining_ns)
    state['freeze_remaining_s'] = (remaining_ns - frozen_ns) / 1e9
    state['frozen_total_s'] = (round(state['frozen_total_s'] * 1e9) + frozen_ns) / 1e9
    state['cloak_remaining_s'] = max(0, round(state['cloak_remaining_s'] * 1e9) - delta_ns) / 1e9
    state['elapsed_s'] = elapsed_s
    valid = position is not None and all(math.isfinite(v) for v in position[:2])
    inside = set()
    for zone in layout.get('treat_zones', []):
        zid = zone['id']
        state['treat_ms'].setdefault(zid, 0)
        center = zone['position']
        if valid and math.hypot(position[0] - center['x'], position[1] - center['y']) <= zone['radius_m']:
            inside.add(zid)
            if zid in state['inside']:
                state['treat_ms'][zid] = min(round(zone['hold_s'] * 1000),
                                            state['treat_ms'][zid] + delta_ms)
    state['inside'] = inside
    if not valid or timer_elapsed(state) >= time_limit_s:
        return
    for item in layout.get('items', []):
        if not item.get('enabled', False) or item['id'] in state['collected_items']:
            continue
        center = item['position']
        distance = math.hypot(position[0] - center['x'], position[1] - center['y'])
        radius = item['pickup_radius_m']
        # Preserve an inclusive decimal-meter boundary despite binary rounding
        # (for example 2.0 - 1.7 is slightly greater than 0.3).
        if distance <= radius or math.isclose(distance, radius, rel_tol=0, abs_tol=1e-12):
            state['collected_items'].append(item['id'])
            effect = item['effect']
            if effect['kind'] == 'freeze':
                state['freeze_remaining_s'] = effect['duration_s']
            elif effect['kind'] == 'cloak':
                state['cloak_remaining_s'] = effect['duration_s']
                state['cloak_blocks_webcams'] = effect['blocks_webcams']


def snapshot(layout, state):
    return {
        'treat': [{'id': zone['id'], 'elapsed_ms': state['treat_ms'].get(zone['id'], 0),
                   'stage': treat_stage(state['treat_ms'].get(zone['id'], 0), zone['hold_s']),
                   'completed': state['treat_ms'].get(zone['id'], 0) >= round(zone['hold_s'] * 1000)}
                  for zone in layout.get('treat_zones', [])],
        'items': [{'id': item['id'], 'collected': item['id'] in state['collected_items']}
                  for item in layout.get('items', [])],
    }


def completed_treat_ids(layout, state):
    """The same progress snapshot drives lamps, exit eligibility and ROS IDs."""
    return [zone['id'] for zone in snapshot(layout, state)['treat'] if zone['completed']]
