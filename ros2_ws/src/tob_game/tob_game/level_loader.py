"""일반 YAML 레벨을 읽고 회차에서 사용할 독립적인 설정을 검증한다."""

import math
from copy import deepcopy
from pathlib import Path

import yaml


class LevelConfigError(ValueError):
    """경로와 설정 키를 포함하는 레벨 오류."""


def config_path(path, config_file=None):
    """상대 경로는 명시한 설정 파일의 부모를 기준으로 해석한다."""
    result = Path(path).expanduser()
    if not result.is_absolute():
        if config_file is None or not Path(config_file).is_absolute():
            raise LevelConfigError(f'{path}: 경로: 상대 경로에는 절대 설정 파일 경로가 필요합니다')
        result = Path(config_file).parent / result
    return result.resolve()


def load_level(path, config_file=None):
    """설정 파일 기준 상속을 해석한 뒤 독립적인 실행 스냅샷을 검증한다."""
    path = config_path(path, config_file)
    return validate_level(_read_inherited(path, ()), path)


def _read_inherited(path, ancestors):
    if path in ancestors:
        raise LevelConfigError(f'{path}: extends: 설정 상속이 순환합니다')
    try:
        with path.open(encoding='utf-8') as stream:
            data = yaml.safe_load(stream)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise LevelConfigError(f'{path}: YAML: 설정 파일을 읽을 수 없습니다 ({exc})') from exc
    if not isinstance(data, dict):
        raise LevelConfigError(f'{path}: YAML: 최상위 딕셔너리가 필요합니다')
    if 'extends' not in data:
        return data
    parent = data.pop('extends')
    if not isinstance(parent, str) or not parent.strip():
        raise LevelConfigError(f'{path}: extends: 비어 있지 않은 설정 경로가 필요합니다')
    base = _read_inherited(config_path(parent, path), (*ancestors, path))

    def merge(base, override):
        result = deepcopy(base)
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = deepcopy(value)
        return result

    return merge(base, data)


def load_requested_level(configured_path, requested_level, config_file=None):
    """명시한 원본 또는 같은 폴더의 levelN.yaml만 선택하고 요청 ID를 검증한다."""
    if type(requested_level) is not int or not 1 <= requested_level <= 5:
        raise LevelConfigError(f'{configured_path}: level: 지원하는 레벨은 1~5입니다')
    configured_path = config_path(configured_path, config_file)
    configured = load_level(configured_path)
    path = configured_path if configured['level'] == requested_level else configured_path.parent / f'level{requested_level}.yaml'
    candidate = configured if path == configured_path else load_level(path)
    if candidate['level'] != requested_level:
        raise LevelConfigError(f'{path}: level: 요청 레벨 {requested_level}와 다릅니다')
    return path, candidate


def validate_level(data, path):
    """메모리의 설정도 같은 규칙으로 검사한다. 편집 도구는 저장 전에 호출한다."""
    path = config_path(path)

    def fail(key, message):
        raise LevelConfigError(f'{path}: {key}: {message}')

    def value(key, expected=None):
        item = data
        for part in key.split('.'):
            if not isinstance(item, dict) or part not in item:
                fail(key, '필수 키가 없습니다')
            item = item[part]
        if item is None:
            fail(key, 'null인 필수 값은 설정 미완성입니다')
        if expected is not None and type(item) is not expected:
            fail(key, '자료형이 올바르지 않습니다')
        return item

    def number(item, key, positive=False, maximum=None):
        if type(item) not in (int, float):
            fail(key, 'bool이 아닌 숫자가 필요합니다')
        try:
            finite = math.isfinite(item)
        except OverflowError:
            finite = False
        if not finite:
            fail(key, '유한한 값이 필요합니다')
        if positive and item <= 0:
            fail(key, '양수여야 합니다')
        if maximum is not None and item > maximum:
            fail(key, '메시지의 표현 범위를 초과했습니다')

    def position(item, key, yaw=False):
        if not isinstance(item, dict):
            fail(key, '좌표 딕셔너리가 필요합니다')
        for axis in ('x', 'y', 'yaw_rad') if yaw else ('x', 'y'):
            if axis not in item or item[axis] is None:
                fail(f'{key}.{axis}', '필수 좌표가 없거나 null입니다')
            number(item[axis], f'{key}.{axis}')

    if not isinstance(data, dict):
        fail('YAML', '최상위 딕셔너리가 필요합니다')
    if not 1 <= value('level', int) <= 5:
        fail('level', '지원하는 레벨은 1~5입니다')
    for key in ('name', 'frame_id'):
        if not value(key, str).strip():
            fail(key, '빈 문자열은 사용할 수 없습니다')
    for key in ('rules.time_limit_s', 'rules.candy.pickup_radius_m',
                'rules.capture.distance_m', 'rules.capture.hold_s',
                'rules.capture.cooldown_s', 'layout.exit_zone.radius_m'):
        number(value(key), key, positive=True, maximum=3.4028234663852886e38)
    for key in ('rules.initial_hp', 'rules.capture.damage_hp'):
        if not 1 <= value(key, int) <= 65535:
            fail(key, 'uint16 범위의 양의 정수(1~65535)가 필요합니다')
    priority = value('rules.simultaneous_result_priority', str)
    if priority not in ('failed', 'cleared'):
        fail('rules.simultaneous_result_priority', 'failed 또는 cleared가 필요합니다')
    for robot in ('pumpkin', 'boo'):
        key = f'layout.start_poses.{robot}'
        position(value(key, dict), key, yaw=True)
    position(value('layout.exit_zone.position', dict), 'layout.exit_zone.position')
    candies = value('layout.candies', list)
    if not 1 <= len(candies) <= 4294967295:
        fail('layout.candies', '비어 있지 않고 uint32로 셀 수 있는 목록이 필요합니다')
    ids = set()
    for index, candy in enumerate(candies):
        key = f'layout.candies[{index}]'
        if not isinstance(candy, dict):
            fail(key, '사탕 딕셔너리가 필요합니다')
        candy_id = candy.get('id')
        if not isinstance(candy_id, str) or not candy_id.strip():
            fail(f'{key}.id', '비어 있지 않은 문자열 ID가 필요합니다')
        if candy_id in ids:
            fail(f'{key}.id', f'중복된 사탕 ID입니다: {candy_id}')
        ids.add(candy_id)
        position(candy.get('position'), f'{key}.position')

    # 트릿존은 선택 항목이다. 있으면 모두 완료해야 탈출할 수 있다.
    treat_zones = data['layout'].get('treat_zones', [])
    if not isinstance(treat_zones, list):
        fail('layout.treat_zones', '목록이 필요합니다')
    treat_ids = set()
    for index, zone in enumerate(treat_zones):
        key = f'layout.treat_zones[{index}]'
        if not isinstance(zone, dict):
            fail(key, '구역 딕셔너리가 필요합니다')
        zid = zone.get('id')
        if not isinstance(zid, str) or not zid.strip() or zid in treat_ids:
            fail(f'{key}.id', '중복되지 않는 문자열 ID가 필요합니다')
        treat_ids.add(zid)
        position(zone.get('position'), f'{key}.position')
        number(zone.get('radius_m'), f'{key}.radius_m', positive=True)
        number(zone.get('hold_s'), f'{key}.hold_s', positive=True)

    items = data['layout'].get('items', [])
    if not isinstance(items, list):
        fail('layout.items', '목록이 필요합니다')
    item_ids = set()
    for index, item in enumerate(items):
        key = f'layout.items[{index}]'
        if not isinstance(item, dict):
            fail(key, '아이템 딕셔너리가 필요합니다')
        iid = item.get('id')
        if not isinstance(iid, str) or not iid.strip() or iid in item_ids:
            fail(f'{key}.id', '중복되지 않는 문자열 ID가 필요합니다')
        item_ids.add(iid)
        position(item.get('position'), f'{key}.position')
        if item.get('kind') not in ('hourglass', 'cloak'):
            fail(f'{key}.kind', '지원하는 아이템은 hourglass와 cloak입니다')
        if type(item.get('enabled')) is not bool:
            fail(f'{key}.enabled', '확정된 획득 규칙의 활성 여부(bool)가 필요합니다')
        for name in ('pickup_radius_m',):
            if item['enabled'] or item.get(name) is not None:
                number(item.get(name), f'{key}.{name}', positive=True)
        effect = item.get('effect')
        expected_effect = 'freeze' if item['kind'] == 'hourglass' else 'cloak'
        if not isinstance(effect, dict) or effect.get('kind') != expected_effect:
            fail(f'{key}.effect', f'{expected_effect} 효과 딕셔너리가 필요합니다')
        if expected_effect == 'cloak' and type(effect.get('blocks_webcams')) is not bool:
            fail(f'{key}.effect.blocks_webcams', '확정된 웹캠 적용 범위(bool)가 필요합니다')
        number(effect.get('duration_s'), f'{key}.effect.duration_s', positive=True)

    # Optional visual-only placements share the actual map frame. They are never
    # consumed by the rule engine or robot control, and introduce no game policy.
    art_zones = data['layout'].get('art_zones', {})
    if not isinstance(art_zones, dict):
        fail('layout.art_zones', '딕셔너리가 필요합니다')
    for kind in ('treat', 'webcam'):
        zones = art_zones.get(kind, [])
        if not isinstance(zones, list):
            fail(f'layout.art_zones.{kind}', '목록이 필요합니다')
        zone_ids = set()
        for index, zone in enumerate(zones):
            key = f'layout.art_zones.{kind}[{index}]'
            if not isinstance(zone, dict):
                fail(key, '구역 딕셔너리가 필요합니다')
            zone_id = zone.get('id')
            if not isinstance(zone_id, str) or not zone_id.strip() or zone_id in zone_ids:
                fail(f'{key}.id', '중복되지 않는 문자열 ID가 필요합니다')
            zone_ids.add(zone_id)
            position(zone.get('position'), f'{key}.position')
            if kind == 'treat':
                number(zone.get('radius_m'), f'{key}.radius_m', positive=True)
                if 'rule_id' in zone:
                    rules_zone = next((z for z in treat_zones if z['id'] == zone['rule_id']), None)
                    if rules_zone is None:
                        fail(f'{key}.rule_id', '기존 트릿존 ID를 참조해야 합니다')
                    if (zone['position'] != rules_zone['position']
                            or zone['radius_m'] != rules_zone['radius_m']):
                        fail(key, '아트 발판과 판정 중심·반경이 같아야 합니다')
            else:
                number(zone.get('yaw_rad'), f'{key}.yaw_rad')
                number(zone.get('range_m'), f'{key}.range_m', positive=True)
                number(zone.get('fov_rad'), f'{key}.fov_rad', positive=True, maximum=2 * math.pi)
    return data