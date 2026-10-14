# 레벨 설정 로더. 표시 설정(backend/config/levelN.yaml)과 ROS 공통 규칙 YAML을 합쳐 검증하고,
# 지도(PGM)를 읽어 /api/session 응답(public_session)을 만든다. 규칙 모듈(interactions.py)은 ROS 쪽 파일을 그대로 쓴다.

import base64
from copy import deepcopy
import importlib.util
import logging
import math
import os
from pathlib import Path

import yaml

from .settings import BACKEND_DIR, CONFIG_DIR

# 같은 저장소의 순수 Python 검증 모듈을 직접 재사용한다.
# mock·좌표 도구에는 rclpy나 설치된 ROS 패키지가 필요하지 않다.
_LOADER_PATH = BACKEND_DIR.parent / 'ros2_ws/src/tob_game/tob_game/level_loader.py'
_spec = importlib.util.spec_from_file_location('tob_shared_level_loader', _LOADER_PATH)
_loader = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_loader)
_interaction_spec = importlib.util.spec_from_file_location(
    'tob_shared_interactions', _LOADER_PATH.with_name('interactions.py'))
interaction_rules = importlib.util.module_from_spec(_interaction_spec)
_interaction_spec.loader.exec_module(interaction_rules)
LevelConfigError = _loader.LevelConfigError
load_common_level = _loader.load_level
load_requested_level = _loader.load_requested_level
validate_common_level = _loader.validate_level
config_path = _loader.config_path
log = logging.getLogger('levels')


def _read_yaml(path: Path) -> dict:
    """YAML 파일을 dict로 읽는다. 읽을 수 없으면 LevelConfigError."""
    try:
        with path.open(encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise LevelConfigError(f"{path}: YAML: 설정을 읽을 수 없습니다 ({exc})") from exc
    if not isinstance(data, dict):
        raise LevelConfigError(f"{path}: YAML: 딕셔너리가 필요합니다")
    return data


def load_display_config(path):
    """표시 전용 설정을 검증한다. CLI 상대 경로는 backend/를 기준으로 한다."""
    path = config_path(path, BACKEND_DIR / 'settings.yaml')
    cfg = _read_yaml(path)

    def fail(key, message):
        """어떤 키가 왜 잘못됐는지 담아 LevelConfigError를 던진다."""
        raise LevelConfigError(f"{path}: {key}: {message}")

    def finite(value, key):
        """유한한 숫자가 아니면 실패로 처리한다."""
        try:
            valid = type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            valid = False
        if not valid:
            fail(key, '유한한 숫자가 필요합니다')

    for key in ('level_config_path', 'map_yaml'):
        if not isinstance(cfg.get(key), str) or not cfg[key].strip():
            fail(key, '비어 있지 않은 파일 경로가 필요합니다')
    for key in ('video_fps', 'heartbeat_radius_m', 'gate_yaw_rad'):
        value = cfg.get(key)
        finite(value, key)
        if key != 'gate_yaw_rad' and value <= 0:
            fail(key, '양수여야 합니다')
    for key in ('cctv', 'boo_patrol'):
        if not isinstance(cfg.get(key), list):
            fail(key, '목록이 필요합니다')
    for index, point in enumerate(cfg['boo_patrol']):
        for axis in ('x', 'y'):
            value = point.get(axis) if isinstance(point, dict) else None
            finite(value, f'boo_patrol[{index}].{axis}')
    return path, cfg


def load_level_config(display_path, level_path=None):
    """표시 설정과 공통 레벨 원본을 읽어 검증하고, 웹·mock이 쓰는 dict 하나로 합친다 (원본과 분리된 사본)."""
    display_path, display = load_display_config(display_path)
    override = level_path if level_path is not None else os.environ.get('TOB_LEVEL_PATH')
    if override is not None:
        if not str(override).strip() or not Path(override).expanduser().is_absolute():
            raise LevelConfigError('TOB_LEVEL_PATH/level_path: 절대 공통 레벨 경로가 필요합니다')
        common_path = config_path(override)
    else:
        common_path = config_path(display['level_config_path'], display_path)
    common = load_common_level(common_path)
    rules, layout = common['rules'], common['layout']
    poses = {}
    for robot in ('pumpkin', 'boo'):
        p = layout['start_poses'][robot]
        poses[robot] = {'x': p['x'], 'y': p['y'], 'yaw': p['yaw_rad']}
    result = deepcopy(display)
    result.update({
        'lv': common['level'], 'name': common['name'],
        'time_limit_s': rules['time_limit_s'], 'hearts': rules['initial_hp'],
        'pick_radius_m': rules['candy']['pickup_radius_m'],
        'pumpkin_start': poses['pumpkin'], 'boo_start': poses['boo'],
        'candies': [{'id': c['id'], 'x': c['position']['x'], 'y': c['position']['y']}
                    for c in layout['candies']],
        'gate': {'x': layout['exit_zone']['position']['x'],
                 'y': layout['exit_zone']['position']['y'], 'yaw': display['gate_yaw_rad']},
        'gate_enter_r': layout['exit_zone']['radius_m'],
        'art_zones': deepcopy(layout.get('art_zones', {'treat': [], 'webcam': []})),
        'items': deepcopy(layout.get('items', [])),
        # 트릿존: 없는 레벨은 빈 목록. 반경·머무는 시간은 존마다 따로 줄 수 있다
        'treat_zones': [{'id': z['id'], 'x': z['position']['x'], 'y': z['position']['y'],
                         'r': z.get('radius_m', 0.3), 'hold': z.get('hold_s', 3.0)}
                        for z in layout.get('treat_zones', [])],
        '_level_path': str(common_path), '_display_path': str(display_path),
        '_map_path': str(config_path(display['map_yaml'], display_path)),
        '_common_level': common,
    })
    log.info('공통 레벨: %s / 표시 설정: %s', common_path, display_path)
    return result


def ensure_level_unchanged(level):
    """공통 레벨 원본이 서버 시작 뒤 바뀌었으면 LevelConfigError. START 전에 확인하며, 바뀌었으면 서버를 재시작해야 한다."""
    if load_common_level(level['_level_path']) != level['_common_level']:
        raise LevelConfigError(
            f"{level['_level_path']}: 공통 설정이 변경되었습니다. 게임 서버를 재시작하세요")


def _read_pgm(path: Path) -> tuple[int, int, int, bytes]:
    """바이너리 PGM(P5) → (width, height, maxval, 픽셀). 헤더의 주석(#)은 건너뛴다."""
    data = path.read_bytes()
    tokens: list[bytes] = []
    pos = 0
    while len(tokens) < 4:
        end = data.index(b"\n", pos)
        tokens += data[pos:end].split(b"#", 1)[0].split()
        pos = end + 1
    if tokens[0] != b"P5":
        raise ValueError(f"바이너리 PGM(P5)이 아니다: {path}")
    w, h, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    return w, h, maxval, data[pos:pos + w * h]


def load_map(map_yaml: Path) -> dict:
    """맵 메타 + 점유 격자. occ는 셀마다 1(벽)/0, PGM과 같은 순서(0행 = 맵 위쪽)."""
    meta = _read_yaml(map_yaml)
    w, h, maxval, pixels = _read_pgm(map_yaml.parent / meta["image"])
    negate = int(meta.get("negate", 0))
    occ_th = float(meta.get("occupied_thresh", 0.65))
    occ = bytes(1 if ((p / maxval) if negate else 1.0 - p / maxval) > occ_th else 0 for p in pixels)
    ox, oy, _yaw = meta["origin"]
    return {"res": meta["resolution"], "w": w, "h": h, "ox": ox, "oy": oy, "occ": occ}


def pack_occ(occ: bytes) -> str:
    """점유 격자를 비트로 묶어 base64로. 셀 i → 바이트 i>>3 의 비트 (i&7)."""
    packed = bytearray((len(occ) + 7) // 8)
    for i, v in enumerate(occ):
        if v:
            packed[i >> 3] |= 1 << (i & 7)
    return base64.b64encode(bytes(packed)).decode()


def public_session(cfg: dict, *, cam=None, mock=False) -> dict:
    """/api/session 응답을 만든다. 아트 미리보기 도구도 같은 함수를 쓴다."""
    return {
        "lv": cfg["lv"],
        "name": cfg["name"],
        "time": cfg["time_limit_s"],
        "pickR": cfg["pick_radius_m"],
        "candies": cfg["candies"],
        "treatZones": cfg.get("treat_zones", []),   # 트릿존이 없는 레벨은 빈 목록
        "items": deepcopy(cfg.get('items', [])),
        "pumpkinStart": cfg["pumpkin_start"],
        # 장식 배치일 뿐이다. 게임 규칙이나 CCTV 감지를 켜지 않는다
        "artZones": deepcopy(cfg.get("art_zones", {"treat": [], "webcam": []})),
        # 옛 화면의 필드는 유지하되 중심·반경은 공통 탈출존에서 파생한다.
        "gate": {**cfg["gate"], "front": 0.0, "zoneR": cfg["gate_enter_r"],
                 "dwell": 0.0, "enterR": cfg["gate_enter_r"]},
        "map": {**{k: v for k, v in cfg["map"].items() if k != "occ"},
                "occ": pack_occ(cfg["map"]["occ"])},
        "cam": cam,
        "net": {"fps": cfg["video_fps"]},
        "hud": {"hearts": cfg["hearts"], "heartbeatR": cfg["heartbeat_radius_m"],
                "cctv": len(cfg["cctv"])},
        "mock": mock,
    }


def load_level(lv: int, *, display_path=None, level_path=None) -> dict:
    """레벨 하나의 설정과 지도를 읽는다. 원본의 레벨 번호가 요청과 다르면 거절한다."""
    path = display_path or CONFIG_DIR / f"level{lv}.yaml"
    cfg = load_level_config(path, level_path)
    if cfg['lv'] != lv:
        raise LevelConfigError(f"{cfg['_level_path']}: level: 요청 레벨 {lv}와 다릅니다")
    cfg['map'] = load_map(Path(cfg['_map_path']))
    return cfg


def load_levels() -> dict:
    """서버 시작 시 설정을 한 번 읽어 API와 게임이 공유할 스냅샷을 만든다."""
    levels = {}
    override = os.environ.get('TOB_LEVEL_PATH')
    if override is not None and (not override.strip() or not Path(override).expanduser().is_absolute()):
        raise LevelConfigError('TOB_LEVEL_PATH: 절대 공통 레벨 경로가 필요합니다')
    for path in sorted(CONFIG_DIR.glob('level*.yaml')):
        selected = None
        if override is not None:
            # 명시한 원본과 같은 폴더에서 각 레벨을 찾는다. 모든 표시 설정을
            # 동일한 TOB_LEVEL_PATH 레벨로 덮어쓰거나 저장소 원본에 폴백하지 않는다.
            requested = int(path.stem.removeprefix('level'))
            selected, _ = load_requested_level(override, requested)
        cfg = load_level_config(path, selected)
        if cfg['lv'] in levels:
            raise LevelConfigError(f"{path}: level: 중복된 레벨 번호입니다")
        cfg['map'] = load_map(Path(cfg['_map_path']))
        levels[cfg['lv']] = cfg
    if 1 not in levels:
        raise LevelConfigError(f"{CONFIG_DIR}: level: 레벨 1 표시 설정이 없습니다")
    return levels


def list_levels() -> list[dict]:
    """명시적으로 다시 읽을 때 사용하는 레벨 목록이다. API는 시작 스냅샷을 쓴다."""
    return [{'id': c['lv'], 'name': c['name'], 'time': c['time_limit_s']}
            for c in load_levels().values()]


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='실제로 선택한 공통 레벨의 절대 경로를 출력합니다')
    parser.add_argument('--config', default=str(CONFIG_DIR / 'level1.yaml'))
    arguments = parser.parse_args()
    print(load_level_config(arguments.config)['_level_path'])
