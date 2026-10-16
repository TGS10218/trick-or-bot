"""회차 JSONL 기록의 중복 방지와 실패 전달을 검증한다."""

import json

import pytest

from tob_game.round_logger import RoundLogger


def test_once_and_failure(tmp_path):
    """같은 회차를 한 번만 기록하고 실패도 한 번만 시도한다."""
    path = tmp_path / 'result/rounds.jsonl'
    logger = RoundLogger(path)
    result = {'round_id': '시험-1', 'phase': 'CLEARED', 'hp': 2}
    assert logger.write(result)
    assert not logger.write(result)
    assert [json.loads(line) for line in path.read_text().splitlines()] == [result]
    failure = RoundLogger(path / 'impossible.jsonl')
    with pytest.raises(OSError, match='기록 실패'):
        failure.write(result)
    assert not failure.write(result)


def test_operating_path(tmp_path):
    """상대 경로와 보호된 소스·설치 폴더를 거절한다."""
    with pytest.raises(ValueError, match='절대 경로'):
        RoundLogger('rounds.jsonl')
    with pytest.raises(ValueError, match='소스 또는 설치'):
        RoundLogger(tmp_path / 'rounds.jsonl', [tmp_path])
