"""Shared, server-owned treat progress and independent item effect clocks.

An hourglass is picked up by walking over it and kept in ``held_items``; the
freeze starts only when the player uses it (``use_item``). A cloak takes effect
immediately on pickup and never enters that inventory. Unused items vanish
with the round.

This module has no ROS, motion, perception, capture, or rendering dependencies.
Call only during RUNNING, using elapsed game time (which excludes PAUSED).
"""

import math


def new_state():
    return {'elapsed_s': 0.0, 'effects_elapsed_s': 0.0, 'treat_ms': {}, 'inside': set(),
            'collected_items': [], 'held_items': [],
            'freeze_remaining_s': 0.0, 'frozen_total_s': 0.0,
            'cloak_remaining_s': 0.0, 'cloak_blocks_webcams': False}


def treat_stage(elapsed_ms, hold_s):
    total = round(hold_s * 1000)
    return sum(elapsed_ms >= threshold for threshold in (total // 3, total * 2 // 3, total))


def timer_elapsed(state, active_elapsed_s=None):
    active = state['effects_elapsed_s'] if active_elapsed_s is None else active_elapsed_s
    active_ns = round(active * 1e9)
    pending_ns = min(max(0, active_ns - round(state['effects_elapsed_s'] * 1e9)),
                     round(state['freeze_remaining_s'] * 1e9))
    return max(0, active_ns - round(state['frozen_total_s'] * 1e9) - pending_ns) / 1e9


def _advance_effects(state, elapsed_s):
    """An item command updates clocks without changing dwell or position state."""
    delta_ns = max(0, round(elapsed_s * 1e9) - round(state['effects_elapsed_s'] * 1e9))
    remaining_ns = round(state['freeze_remaining_s'] * 1e9)
    frozen_ns = min(delta_ns, remaining_ns)
    state['freeze_remaining_s'] = (remaining_ns - frozen_ns) / 1e9
    state['frozen_total_s'] = (round(state['frozen_total_s'] * 1e9) + frozen_ns) / 1e9
    state['cloak_remaining_s'] = max(0, round(state['cloak_remaining_s'] * 1e9) - delta_ns) / 1e9
    state['effects_elapsed_s'] = max(state['effects_elapsed_s'], elapsed_s)


def advance(layout, state, elapsed_s, position, *, time_limit_s=math.inf):
    """Keep dwell outside, collect each ID once, hold hourglasses, apply cloaks."""
    delta_ms = max(0, round(elapsed_s * 1000) - round(state['elapsed_s'] * 1000))
    # Nanosecond clocks avoid display jitter. Dwell retains its millisecond
    # thresholds, including the interval before a between-tick item command.
    _advance_effects(state, elapsed_s)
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
            if item['kind'] == 'hourglass' and effect['kind'] == 'freeze':
                state['held_items'].append(item['id'])
            elif effect['kind'] == 'cloak':
                state['cloak_remaining_s'] = effect['duration_s']
                state['cloak_blocks_webcams'] = effect['blocks_webcams']


def _held_hourglass(layout, state):
    items = {item['id']: item for item in layout.get('items', [])}
    return next((items[item_id] for item_id in state['held_items']
                 if item_id in items and items[item_id].get('enabled', False)
                 and items[item_id]['kind'] == 'hourglass'
                 and items[item_id]['effect']['kind'] == 'freeze'), None)


def can_use_item(state, layout):
    """Only a configured held hourglass can start a non-overlapping freeze."""
    return state['freeze_remaining_s'] <= 0 and _held_hourglass(layout, state) is not None


def use_item(layout, state, elapsed_s=None):
    """Start the effect of the oldest held item; return its ID, or None if it cannot be used now.

    Pass the current game time so the freeze starts at the moment of use instead of at
    the previous tick (the countdown never steps back).
    """
    if not can_use_item(state, layout):
        return None
    item = _held_hourglass(layout, state)
    if elapsed_s is not None:
        _advance_effects(state, elapsed_s)
    item_id = item['id']
    state['held_items'].remove(item_id)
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
