# 레벨 설정의 트릿존이 /api/session 응답까지 전달되는지 검사.

"""트릿존이 레벨 설정에서 프론트로 나가는 세션 응답까지 전달되는지 본다."""
from backend.app import levels


def test_level_two_treat_zone_reaches_the_web_session(monkeypatch):
    monkeypatch.delenv('TOB_LEVEL_PATH', raising=False)
    configs = levels.load_levels()

    zones = levels.public_session(configs[2])['treatZones']
    assert zones, '레벨 2 설정의 treat_zones가 세션 응답에서 빠졌다'
    for zone in zones:
        assert set(zone) == {'id', 'x', 'y', 'r', 'hold'}
        assert zone['r'] > 0 and zone['hold'] > 0


def test_levels_without_treat_zones_send_an_empty_list(monkeypatch):
    monkeypatch.delenv('TOB_LEVEL_PATH', raising=False)
    configs = levels.load_levels()

    assert levels.public_session(configs[1])['treatZones'] == []
