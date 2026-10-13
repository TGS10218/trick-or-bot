"""Shared, server-owned treat progress and hourglass freeze effect.

An hourglass is picked up by walking over it and kept in ``held_items``; the
freeze starts only when the player uses it (``use_item``). Unused items vanish
with the round.

This module has no ROS, motion, perception, capture, or rendering dependencies.
Call only during RUNNING, using elapsed game time (which excludes PAUSED).
"""

import math


def new_state():
    return {'elapsed_s': 0.0, 'treat_ms': {}, 'inside': set(),
            'collected_items': [], 'held_items': [],
            'freeze_remaining_s': 0.0, 'frozen_total_s': 0.0}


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
    """Keep progress outside; cap once complete; collect an item ID only once.

    Picking an item up only moves it into ``held_items``; ``use_item`` starts the effect.
    """
    delta_ms = max(0, round(elapsed_s * 1000) - round(state['elapsed_s'] * 1000))
    # Treat speech keeps its existing millisecond thresholds. The countdown and
    # effect share nanosecond arithmetic so uneven ticks cannot make a frozen
    # timer oscillate across a displayed whole-second boundary.
    delta_ns = max(0, round(elapsed_s * 1e9) - round(state['elapsed_s'] * 1e9))
    remaining_ns = round(state['freeze_remaining_s'] * 1e9)
    frozen_ns = min(delta_ns, remaining_ns)
    state['freeze_remaining_s'] = (remaining_ns - frozen_ns) / 1e9
    state['frozen_total_s'] = (round(state['frozen_total_s'] * 1e9) + frozen_ns) / 1e9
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
        if math.hypot(position[0] - center['x'], position[1] - center['y']) <= item['pickup_radius_m']:
            state['collected_items'].append(item['id'])
            state['held_items'].append(item['id'])


def can_use_item(state):
    """Return whether a held item can be used now (none is running yet)."""
    return bool(state['held_items']) and state['freeze_remaining_s'] <= 0


def use_item(layout, state, elapsed_s=None):
    """Start the effect of the oldest held item; return its ID, or None if it cannot be used now.

    Pass the current game time so the freeze starts at the moment of use instead of at
    the previous tick (the countdown never steps back).
    """
    if not can_use_item(state):
        return None
    item_id = state['held_items'].pop(0)
    item = next(item for item in layout.get('items', []) if item['id'] == item_id)
    if elapsed_s is not None:
        state['elapsed_s'] = max(state['elapsed_s'], elapsed_s)
    state['freeze_remaining_s'] = item['effect']['duration_s']
    return item_id


def snapshot(layout, state):
    return {
        'treat': [{'id': zone['id'], 'elapsed_ms': state['treat_ms'].get(zone['id'], 0),
                   'stage': treat_stage(state['treat_ms'].get(zone['id'], 0), zone['hold_s']),
                   'completed': state['treat_ms'].get(zone['id'], 0) >= round(zone['hold_s'] * 1000)}
                  for zone in layout.get('treat_zones', [])],
        'items': [{'id': item['id'], 'collected': item['id'] in state['collected_items'],
                   'held': item['id'] in state['held_items']}
                  for item in layout.get('items', [])],
    }


def completed_treat_ids(layout, state):
    """The same progress snapshot drives lamps, exit eligibility and ROS IDs."""
    return [zone['id'] for zone in snapshot(layout, state)['treat'] if zone['completed']]
