"""DDS 노드 없이 그래프 경계만 대체해 연결 진단과 실패 격리를 검사한다."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from rclpy.duration import Duration
from rclpy.qos import (DurabilityPolicy, LivelinessPolicy, qos_check_compatible, QoSCompatibility,
                       QoSProfile, ReliabilityPolicy)
from rclpy.topic_endpoint_info import TopicEndpointInfo
from rclpy.type_hash import TypeHash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tob_game.capture_diagnostics import connection_report  # noqa: E402,I100


def writer(name, message, reliable=True, gid=1):
    """메시지 타입과 QoS를 갖춘 실제 ROS 그래프 메타데이터를 만든다."""
    return TopicEndpointInfo(
        node_name=name, node_namespace='/pc3', topic_type=f'tob_interfaces/msg/{message}',
        endpoint_gid=[gid] * 24,
        qos_profile=QoSProfile(
            depth=1, durability=DurabilityPolicy.VOLATILE,
            reliability=ReliabilityPolicy.RELIABLE if reliable else ReliabilityPolicy.BEST_EFFORT))


@pytest.fixture
def graph():
    """해결된 토픽명과 발행·구독 메타데이터만 모의한다. DDS에는 연결하지 않는다."""
    observation = SimpleNamespace(
        topic_name='/remapped/observation', qos_profile=QoSProfile(depth=1),
        get_publisher_count=lambda: 1)
    state = SimpleNamespace(topic_name='/remapped/state', get_subscription_count=lambda: 1,
                            qos_profile=QoSProfile(depth=1))
    event = SimpleNamespace(topic_name='/remapped/event', get_subscription_count=lambda: 1)
    endpoints = {
        observation.topic_name: [writer('localizer', 'TargetObservation')],
        state.topic_name: [writer('manager', 'GameState')],
        event.topic_name: [writer('manager', 'GameEvent')],
    }
    readers = {state.topic_name: [writer('web_backend', 'GameState')]}
    queries, reader_queries = [], []

    def get_publishers(topic):
        queries.append(topic)
        return endpoints[topic]

    def get_subscriptions(topic):
        reader_queries.append(topic)
        return readers[topic]

    node = SimpleNamespace(get_publishers_info_by_topic=get_publishers,
                           get_subscriptions_info_by_topic=get_subscriptions,
                           get_name=lambda: 'manager', get_namespace=lambda: '/pc3')
    return SimpleNamespace(node=node, observation=observation, state=state, event=event,
                           endpoints=endpoints, queries=queries,
                           readers=readers, reader_queries=reader_queries)


def report(graph):
    """세 연결 경계를 검사하는 진단 함수를 호출한다."""
    return connection_report(graph.node, graph.observation, graph.state, graph.event)


def test_resolved_topics_and_delivery_limit_are_reported(graph):
    """remap한 실제 토픽과 endpoint 신원을 출력하되 UI 전달 성공을 단정하지 않는다."""
    text, warning = report(graph)
    assert not warning
    assert graph.queries == ['/remapped/observation', '/remapped/state',
                             '/remapped/state', '/remapped/event']
    assert graph.reader_queries == ['/remapped/state']
    for expected in ['/pc3/localizer', 'TargetObservation', 'RELIABLE/VOLATILE',
                     'gid=0101010101010101', 'state 구독자 연결 수=1',
                     'event 구독자 연결 수=1', '전달 확인이 아님', 'CLI/rosbag',
                     '/pc3/web_backend', '백엔드 수신 확인을 대신하지 않음']:
        assert expected in text


def test_absent_observation_writer_is_distinct_from_no_matched_writer(graph):
    """관측 노드 미발견을 실제 연결 수와 함께 표시한다."""
    graph.endpoints[graph.observation.topic_name] = []
    graph.observation.get_publisher_count = lambda: 0
    text, warning = report(graph)
    assert warning
    assert '관측 발행자 미발견' in text
    assert 'observation 발행자 연결 수=0' in text


def test_best_effort_writer_warns_for_reliable_reader(graph):
    """그래프에 보이더라도 RELIABLE 구독자에게 못 보내는 관측 발행자를 식별한다."""
    graph.endpoints[graph.observation.topic_name] = [
        writer('best_effort_localizer', 'TargetObservation', reliable=False)]
    graph.observation.get_publisher_count = lambda: 0
    text, warning = report(graph)
    assert warning
    assert '발견 발행자=1' in text
    assert 'BEST_EFFORT/VOLATILE' in text
    assert 'QoS 비호환=1' in text
    assert '/pc3/best_effort_localizer' in text


def test_subscription_actual_qos_controls_compatibility_check(graph):
    """진단이 고정 기본값 대신 실제 구독 QoS를 사용한다."""
    graph.endpoints[graph.observation.topic_name] = [
        writer('best_effort_localizer', 'TargetObservation', reliable=False)]
    graph.observation.qos_profile = QoSProfile(
        depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
    text, warning = report(graph)
    assert not warning
    assert 'QoS 비호환' not in text


@pytest.mark.parametrize(('kind', 'message'), [('state', 'GameState'), ('event', 'GameEvent')])
def test_duplicate_managers_are_reported_even_with_same_node_name(graph, kind, message):
    """같은 이름의 실제·가짜 manager도 endpoint 수와 GID로 구분한다."""
    publisher = getattr(graph, kind)
    graph.endpoints[publisher.topic_name].append(writer('manager', message, gid=2))
    text, warning = report(graph)
    assert warning
    assert f'복수 {kind} 발행자' in text
    assert 'gid=0101010101010101' in text
    assert 'gid=0202020202020202' in text


@pytest.mark.parametrize('kind', ['state', 'event'])
def test_no_outgoing_subscribers_are_reported(graph, kind):
    """발행 API 성공과 수신자 존재를 혼동하지 않는다."""
    getattr(graph, kind).get_subscription_count = lambda: 0
    text, warning = report(graph)
    assert warning
    assert f'{kind} 구독자 연결 수=0 (연결 없음)' in text


def test_wrong_type_is_reported(graph):
    """이름이 같아도 타입이 다른 관측 토픽은 수신 가능하다고 표시하지 않는다."""
    graph.endpoints[graph.observation.topic_name] = [writer('wrong_publisher', 'GameState')]
    text, warning = report(graph)
    assert warning
    assert '메시지 타입 불일치=1, 필요=tob_interfaces/msg/TargetObservation' in text


def test_details_bounded_but_all_qos_profiles_checked(graph):
    """다섯 번째 이후 노드 상세를 생략해도 비호환 수는 누락하지 않는다."""
    graph.endpoints[graph.observation.topic_name] = [
        writer(f'localizer_{index}', 'TargetObservation', reliable=index < 4)
        for index in range(6)]
    text, warning = report(graph)
    assert warning
    assert '발견 발행자=6' in text
    assert '외 2개' in text
    assert 'QoS 비호환=2' in text
    assert '/pc3/localizer_4(type=' not in text


def test_graph_exception_does_not_prevent_remaining_connection_checks(graph):
    """그래프 일부 조회 실패가 게임 루프로 전파되거나 다른 연결 진단을 막지 않는다."""
    original = graph.node.get_publishers_info_by_topic

    def broken(topic):
        if topic == graph.observation.topic_name:
            raise RuntimeError('middleware unavailable')
        return original(topic)

    graph.node.get_publishers_info_by_topic = broken
    text, warning = report(graph)
    assert warning
    assert 'observation 그래프 조회 실패: RuntimeError' in text
    assert 'state 구독자 연결 수=1' in text
    assert 'event 구독자 연결 수=1' in text


def test_count_exception_is_unknown_instead_of_zero(graph):
    """연결 조회 실패는 연결이 0개라는 확정 결과와 구분한다."""
    def broken():
        raise RuntimeError('publisher unavailable')

    graph.state.get_subscription_count = broken
    text, warning = report(graph)
    assert warning
    assert 'state 구독자 연결 수=unknown (RuntimeError' in text
    assert 'state 구독자 연결 수=0' not in text


def test_state_reader_qos_uses_actual_publisher_as_offered_side(graph):
    """상태 발행자가 BEST_EFFORT면 RELIABLE 백엔드와의 비호환을 관측 경로와 구분한다."""
    local = graph.endpoints[graph.state.topic_name][0]
    local.qos_profile.reliability = ReliabilityPolicy.BEST_EFFORT
    text, warning = report(graph)
    assert warning
    assert 'state→구독자 QoS 비호환=1' in text
    assert '/pc3/web_backend' in text
    assert 'observation 발행자 연결 수=1' in text


def test_state_reader_durability_mismatch_is_reported(graph):
    """신뢰성이 같아도 구독자가 요구하는 내구성을 못 채우는 경우를 기록한다."""
    reader = graph.readers[graph.state.topic_name][0]
    reader.qos_profile.durability = DurabilityPolicy.TRANSIENT_LOCAL
    text, warning = report(graph)
    assert warning
    assert 'RELIABLE/TRANSIENT_LOCAL' in text
    assert 'state→구독자 QoS 비호환=1' in text


def test_state_reader_wrong_type_is_reported(graph):
    """상태 토픽의 메시지 타입이 다른 구독자를 UI 정상 연결로 보지 않는다."""
    graph.readers[graph.state.topic_name] = [writer('wrong_backend', 'GameEvent')]
    text, warning = report(graph)
    assert warning
    assert 'state 구독 메시지 타입 불일치=1' in text
    assert '/pc3/wrong_backend' in text


def test_state_reader_discovery_empty_is_reported(graph):
    """수신 노드가 발견되지 않는 경로도 상태 구독 수 조회와 별도로 남긴다."""
    graph.readers[graph.state.topic_name] = []
    text, warning = report(graph)
    assert warning
    assert 'state=/remapped/state 발견 구독자=0' in text
    assert 'state 구독자 미발견' in text


def test_reader_details_bounded_but_hidden_incompatibility_checked(graph):
    """CLI·rosbag 상세 폭주를 제한해도 생략된 백엔드의 QoS 오류를 누락하지 않는다."""
    readers = [writer(f'cli_{index}', 'GameState') for index in range(6)]
    readers[-1].node_name = 'web_backend'
    readers[-1].qos_profile.durability = DurabilityPolicy.TRANSIENT_LOCAL
    graph.readers[graph.state.topic_name] = readers
    text, warning = report(graph)
    assert warning
    assert '발견 구독자=6' in text
    assert '외 2개' in text
    assert '/pc3/cli_4(type=' not in text
    assert 'state→구독자 QoS 비호환=1' in text
    assert '/pc3/web_backend' in text


def test_state_readers_query_failure_does_not_hide_event_or_matched_counts(graph):
    """상태 수신자 상세 조회가 실패해도 다른 그래프와 연결 수 진단을 완료한다."""
    def broken(topic):
        raise RuntimeError('subscription graph unavailable')

    graph.node.get_subscriptions_info_by_topic = broken
    text, warning = report(graph)
    assert warning
    assert 'state 구독자 조회 실패: RuntimeError' in text
    assert 'state 구독자 연결 수=1' in text
    assert 'event=/remapped/event 발견 발행자=1' in text
    assert 'event 구독자 연결 수=1' in text


def test_gid_tail_distinguishes_endpoints_in_same_participant(graph):
    """앞부분이 같은 DDS participant의 복수 엔드포인트도 GID 뒷부분으로 식별한다."""
    first = writer('same_manager', 'GameState')
    second = writer('same_manager', 'GameState')
    first.endpoint_gid = [1] * 23 + [2]
    second.endpoint_gid = [1] * 23 + [3]
    graph.endpoints[graph.state.topic_name] = [first, second]
    text, warning = report(graph)
    assert warning
    assert f'gid={bytes(first.endpoint_gid).hex()}' in text
    assert f'gid={bytes(second.endpoint_gid).hex()}' in text


def resolved_qos(deadline_ns=2**63 - 1):
    """Fast DDS 그래프가 기본 무한 기간을 해석해서 돌려주는 QoS를 재현한다."""
    return QoSProfile(
        depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE,
        liveliness=LivelinessPolicy.AUTOMATIC, deadline=Duration(nanoseconds=deadline_ns),
        liveliness_lease_duration=Duration(nanoseconds=2**63 - 1))


def test_resolved_infinite_durations_do_not_create_false_qos_error(graph):
    """실제 rclpy에서 발생하는 생성 기본값 0 대 DDS 무한 기간 오탐을 방지한다."""
    local = graph.endpoints[graph.state.topic_name][0]
    reader = graph.readers[graph.state.topic_name][0]
    local.qos_profile = resolved_qos()
    reader.qos_profile = resolved_qos()
    compatibility, reason = qos_check_compatible(graph.state.qos_profile, reader.qos_profile)
    assert compatibility == QoSCompatibility.ERROR
    assert 'Subscription has a deadline, but publisher does not' in reason
    text, warning = report(graph)
    assert not warning
    assert 'state→구독자 QoS 비호환' not in text
    assert graph.state.qos_profile.deadline.nanoseconds == 0  # 판정·발행 QoS 변경 없음


def test_resolved_finite_deadline_mismatch_is_still_reported(graph):
    """무한 기간 오탐 수정이 실제 유한 deadline 요구의 비호환을 숨기지 않는다."""
    graph.endpoints[graph.state.topic_name][0].qos_profile = resolved_qos()
    graph.readers[graph.state.topic_name][0].qos_profile = resolved_qos(1_000_000_000)
    text, warning = report(graph)
    assert warning
    assert 'state→구독자 QoS 비호환=1' in text


@pytest.mark.parametrize('candidates', [0, 2])
def test_missing_or_ambiguous_local_writer_does_not_compare_requested_defaults(graph, candidates):
    """동명 중복의 임의 endpoint나 미해석 기본값을 로컬 DDS 정책으로 쓰지 않는다."""
    graph.endpoints[graph.state.topic_name] = [
        writer('manager', 'GameState', gid=index + 1) for index in range(candidates)]
    graph.readers[graph.state.topic_name][0].qos_profile = resolved_qos()
    text, _ = report(graph)
    assert f'로컬 발행 endpoint 후보={candidates}' in text
    assert 'state 발행 QoS·스키마 해시 미확정' in text
    assert 'state→구독자 QoS 비호환' not in text


def test_known_game_state_schema_mismatch_is_separate_from_qos(graph):
    """실제 로그의 신·구 GameState 해시 차이를 QoS 및 수신 실패와 구분한다."""
    current = bytes.fromhex('577b6e3805aea5c3d830b8cbaf61681a0bcd574146d271b6bb361c9a13629dc9')
    old = bytes.fromhex('d70890e81ef494f63314ec499cb459ecce9b7dbccf55432910ba5204567627e7')
    graph.endpoints[graph.state.topic_name][0].topic_type_hash = TypeHash(version=1, value=current)
    graph.readers[graph.state.topic_name][0].topic_type_hash = TypeHash(version=1, value=old)
    text, warning = report(graph)
    assert warning
    assert 'GameState 스키마 해시 불일치=1' in text
    assert f'발행=RIHS01_{current.hex()}, 구독=RIHS01_{old.hex()}' in text
    assert '수신 실패 확정 아님' in text
    assert 'state→구독자 QoS 비호환' not in text


@pytest.mark.parametrize('same_hash', [False, True])
def test_unknown_or_matching_hash_does_not_report_schema_mismatch(graph, same_hash):
    """보고되지 않은 해시나 일치하는 해시는 배포 불일치의 증거가 아니다."""
    local = graph.endpoints[graph.state.topic_name][0]
    local.topic_type_hash = TypeHash(version=1, value=bytes([1] * 32))
    if same_hash:
        graph.readers[graph.state.topic_name][0].topic_type_hash = local.topic_type_hash
    text, warning = report(graph)
    assert not warning
    assert '스키마 해시 불일치' not in text
