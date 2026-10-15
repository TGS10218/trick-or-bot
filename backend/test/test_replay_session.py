# 리플레이 저장: Game을 읽기만 하는 관찰자(ReplayLog)가 mock 한 판을 파일로 남기고, 실패·리셋은 남기지 않으며,
# 기록 오류가 게임을 막지 않는지 본다. Game은 수정하지 않는다.

"""Game + MockBridge + ReplayLog(관찰자). 시계는 가짜 단조 시계로 손으로 움직이고, 파일은 conftest의 임시 폴더에만 쓴다."""
import asyncio
import json
import logging

import pytest

from backend.app import levels, replay_recorder, replay_session, settings
from backend.app.bridge.mock_bridge import MockBridge
from backend.app.game import Game
from backend.app.replay_recorder import FMT as rf_fmt, level_fp
from backend.app.replay_session import ReplayLog, save


@pytest.fixture
def level_configs(config_files, monkeypatch):
    display, _, _ = config_files
    monkeypatch.setattr(levels, 'CONFIG_DIR', display.parent)
    return levels.load_levels()


class Clock:
    """관찰자가 쓰는 단조 시계만 손으로 움직인다 (게임 자체의 시계는 건드리지 않는다)."""
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(replay_session, 'time', fake)
    return fake


def new_game(level_configs):
    """(게임, 브리지, 관찰자). 관찰자는 Game에 붙지 않고 밖에서 읽는다."""
    bridge = MockBridge(level_configs[1])
    game = Game(level_configs[1], bridge, level_configs)
    return game, bridge, ReplayLog(game)


async def tick(game, replay, clock, dt=0.1):
    """게임 판정 한 주기 뒤에 관찰자가 한 번 읽는다 (서버에서는 두 태스크가 각자 0.1초마다 돈다)."""
    clock.now += dt
    await game._mock_tick()
    replay.poll()


async def play_to_clear(game, replay, bridge, clock):
    """사탕 두 개를 차례로 먹고 탈출문에 들어가 클리어한다. 마지막 사탕과 클리어는 같은 주기에 일어난다."""
    assert await game.start() is None
    for _ in range(3):
        await tick(game, replay, clock)
    for cid, (cx, cy) in game.candies.items():
        bridge._pumpkin.x, bridge._pumpkin.y = cx, cy
        await tick(game, replay, clock)
    assert game.state == 'clear'
    return game.round_id


def files(replay):
    return sorted(p.name for p in replay.directory.iterdir()) if replay.directory.exists() else []


def load(replay, round_id):
    return json.loads((replay.directory / f'{round_id}.json').read_text(encoding='utf-8'))


# ---- 클리어 → 파일 ----
def test_cleared_round_leaves_one_file_with_every_candy_the_start_position_and_the_last_event(level_configs, clock):
    game, bridge, replay = new_game(level_configs)
    round_id = asyncio.run(play_to_clear(game, replay, bridge, clock))

    assert files(replay) == [f'{round_id}.json']                            # 파일 하나, 임시 파일 없음
    doc = load(replay, round_id)
    meta = doc['meta']
    assert (meta['level'], meta['mock'], meta['end_reason'], meta['recorder']) == (1, True, 'cleared', 'backend')
    assert meta['game_version'] == replay_session.game_version() and meta['level_fp'] == level_fp(game.level)
    assert [e['candy_id'] for e in doc['events'] if e['kind'] == 'CANDY'] == ['first-id', 'last-id']  # 마지막 사탕도 있다
    assert doc['tracks']['pumpkin'][0] == [0, 4.0, 4.0, 0.73]               # 첫 점은 시작 자세 (fixture: 4, 4, 0.73)
    assert doc['tracks']['boo'] and meta['duration_ms'] == 400              # 첫 주기가 t=0이라 5번의 주기는 4개의 간격(0.4초)
    assert meta['timer_ms'] >= 0 and not replay.recorder.active and replay.directory == settings.REPLAY_DIR
    assert replay.saved == {round_id: {'fmt': rf_fmt, 'level_fp': level_fp(game.level), 'mock': True}}    # 기록 저장 때 잇는 값(T1)
    last = doc['events'][-1]       # 마지막 사탕과 클리어가 같은 주기여도 마지막 스냅샷이 사건을 메운다
    assert last['kind'] == 'CANDY' and last['candy_id'] == 'last-id' and (last['x'], last['y']) == (1.0, 0.0)


# ---- 클리어가 아닌 끝: 남기지 않는다 ----
def test_failed_and_reset_rounds_leave_no_file_and_next_round_starts_clean(level_configs, clock):
    game, bridge, replay = new_game(level_configs)

    async def run():
        assert await game.start() is None
        for _ in range(3):
            await tick(game, replay, clock)
        assert replay.recorder.active
        for _ in range(game.hud['hp']):                                     # 하트가 모두 닳아 실패
            await game.hit()
        assert game.state == 'over'
        replay.poll()
        assert not replay.recorder.active
        assert await game.start() is None                                   # 실패 뒤 새 판
        for _ in range(3):
            await tick(game, replay, clock)
        assert replay.recorder.active
        assert await game.reset() is None                                   # 진행 중 리셋
        replay.poll()
        assert not replay.recorder.active
        return await play_to_clear(game, replay, bridge, clock)
    round_id = asyncio.run(run())
    assert files(replay) == [f'{round_id}.json']                            # 마지막 클리어 판 하나뿐
    doc = load(replay, round_id)
    assert doc['tracks']['pumpkin'][0][0] == 0 and 'HIT' not in [e['kind'] for e in doc['events']]  # 앞 판의 것이 섞이지 않음


def test_new_round_started_before_the_observer_saw_the_end_does_not_inherit_the_old_one(level_configs, clock):
    """관찰자가 리셋을 보지 못한 채 같은 상태(run)의 새 판이 시작돼도, 판 번호가 달라 이전 기록은 버려진다."""
    game, bridge, replay = new_game(level_configs)

    async def run():
        assert await game.start() is None
        for _ in range(3):
            await tick(game, replay, clock)
        old = replay._round_id
        assert await game.reset() is None and await game.start() is None     # 관찰자는 그 사이를 못 봤다
        for _ in range(2):
            await tick(game, replay, clock)
        return old
    old = asyncio.run(run())
    assert replay.recorder.active and replay._round_id == game.round_id != old
    assert replay.recorder._tracks['pumpkin'].points[0][0] == 0             # 새 판의 첫 점이 t=0


# ---- 기록이 실패해도 게임은 그대로 ----
@pytest.mark.parametrize('broken', ['recorder', 'disk'])
def test_recorder_or_write_failure_does_not_stop_the_game_or_the_score_and_leaves_no_file(level_configs, clock, monkeypatch, broken):
    game, bridge, replay = new_game(level_configs)

    def boom(*args):
        raise RuntimeError('고장')
    if broken == 'recorder':
        monkeypatch.setattr(replay.recorder, 'observe', boom)
    else:
        monkeypatch.setattr(replay_session, 'save', boom)
    asyncio.run(play_to_clear(game, replay, bridge, clock))
    assert game.state == 'clear' and game.last_clear['saved'] is False and game.last_clear['time'] >= 0
    assert files(replay) == [] and not replay.recorder.active


# ---- 끄기·건너뛰기 ----
def test_overflow_means_no_replay_but_the_clear_and_the_game_are_untouched(level_configs, clock, monkeypatch, caplog):
    monkeypatch.setattr(replay_recorder, 'MAX_EVENTS', 1)                  # 사탕 두 개 → 사건 2개: 상한에 닿는다
    game, bridge, replay = new_game(level_configs)
    with caplog.at_level(logging.WARNING, logger='replay'):
        asyncio.run(play_to_clear(game, replay, bridge, clock))
    assert game.state == 'clear' and game.last_clear['time'] >= 0
    assert files(replay) == [] and not replay.recorder.active
    assert any('저장하지 않습니다' in r.getMessage() for r in caplog.records)


def test_only_the_latest_saved_rounds_are_remembered_for_linking_records(level_configs, clock, monkeypatch):
    monkeypatch.setattr(replay_session, 'SAVED_LIMIT', 1)
    game, bridge, replay = new_game(level_configs)

    async def run():
        first = await play_to_clear(game, replay, bridge, clock)
        return first, await play_to_clear(game, replay, bridge, clock)         # 같은 서버에서 다음 판 (clear → start)
    first, second = asyncio.run(run())
    assert list(replay.saved) == [second] and first != second and len(files(replay)) == 2     # 파일은 둘 다 있고, 연결 정보는 최근 것만


def test_switch_off_records_nothing(level_configs, clock, monkeypatch):
    monkeypatch.setattr(settings, 'REPLAY_LOG', False)
    game, bridge, replay = new_game(level_configs)
    asyncio.run(play_to_clear(game, replay, bridge, clock))
    assert game.state == 'clear' and files(replay) == [] and not replay.recorder.active


def test_pause_time_is_not_part_of_the_replay_clock_and_marks_pause_and_resume(level_configs, clock):
    game, bridge, replay = new_game(level_configs)

    async def run():
        assert await game.start() is None
        for _ in range(5):
            await tick(game, replay, clock)
        assert await game.pause() is None
        for _ in range(50):                                                 # 5초 동안 멈춰 있다
            await tick(game, replay, clock)
        assert await game.resume() is None
        for _ in range(5):
            await tick(game, replay, clock)
        for cid, (cx, cy) in game.candies.items():
            bridge._pumpkin.x, bridge._pumpkin.y = cx, cy
            await tick(game, replay, clock)
        return game.round_id
    doc = load(replay, asyncio.run(run()))
    assert [(e['kind'], e['t']) for e in doc['events'] if e['kind'] in ('PAUSE', 'RESUME')] == [('PAUSE', 500), ('RESUME', 500)]
    assert doc['meta']['duration_ms'] == 1100                               # 12번의 주기(5 + 5 + 2)는 11개의 간격. 5초 멈춤은 빠짐


def test_stale_pose_becomes_a_gap_and_a_null_event_position(level_configs, clock, monkeypatch):
    """관찰자는 나이가 붙은 위치(*_pose_checked)를 읽는다: 오래된 위치(0.9초)는 구간이 되고 그 사이 사건의 위치는 null이다."""
    game, bridge, replay = new_game(level_configs)
    stale = {'on': False}
    plain = bridge.pumpkin_pose_checked

    def checked():
        pose = plain()
        return None if pose is None else (*pose[:3], 0.9 if stale['on'] else pose[3])
    monkeypatch.setattr(bridge, 'pumpkin_pose_checked', checked)
    candies = list(game.candies.values())

    async def run():
        assert await game.start() is None
        for _ in range(3):
            await tick(game, replay, clock)
        stale['on'] = True
        for _ in range(7):                                                   # 0.7초 동안 낡은 위치
            await tick(game, replay, clock)
        bridge._pumpkin.x, bridge._pumpkin.y = candies[0]                   # 그 사이 첫 사탕 자리로 옮겨 먹는다
        await tick(game, replay, clock)
        stale['on'] = False
        await tick(game, replay, clock)
        bridge._pumpkin.x, bridge._pumpkin.y = candies[1]
        await tick(game, replay, clock)
        assert game.state == 'clear'
        return game.round_id
    doc = load(replay, asyncio.run(run()))

    assert len(doc['gaps']['pumpkin']) == 1 and doc['gaps']['boo'] == []
    first, second = [e for e in doc['events'] if e['kind'] == 'CANDY']
    assert (first['x'], first['y']) == (None, None)                          # 낡은 위치로는 사건 위치를 적지 않는다
    assert (second['x'], second['y']) == candies[1]                          # 위치가 돌아온 뒤의 사건은 정상


# ---- save: 파일 쓰기 ----
DOC = {'meta': {'end_reason': '탈출 성공'}, 'tracks': {'pumpkin': [], 'boo': []}, 'sg': [], 'events': []}
ROUND = '123e4567-e89b-42d3-a456-426614174000'


def test_save_writes_one_line_json_and_never_overwrites(tmp_path):
    path = save(tmp_path / 'nested' / 'replays', ROUND, DOC)                 # 폴더가 없어도 만든다
    assert [p.name for p in path.parent.iterdir()] == [f'{ROUND}.json']        # 임시 파일이 남지 않는다
    assert json.loads(path.read_text(encoding='utf-8')) == DOC and b'\n' not in path.read_bytes()
    with pytest.raises(FileExistsError):
        save(path.parent, ROUND, {**DOC, 'meta': {}})
    assert json.loads(path.read_text(encoding='utf-8')) == DOC


@pytest.mark.parametrize('round_id', ['../../escape', ROUND.upper(), f'{ROUND}/x', None])
def test_save_refuses_round_ids_that_are_not_uuids_and_touches_nothing(tmp_path, round_id):
    with pytest.raises(ValueError):
        save(tmp_path / 'replays', round_id, DOC)
    assert list(tmp_path.iterdir()) == []


def test_failed_save_leaves_no_file_and_no_temp(tmp_path, monkeypatch):
    def boom(*args):
        raise OSError('디스크 오류')
    monkeypatch.setattr(replay_session.os, 'replace', boom)
    with pytest.raises(OSError):
        save(tmp_path, ROUND, DOC)
    assert list(tmp_path.iterdir()) == []
