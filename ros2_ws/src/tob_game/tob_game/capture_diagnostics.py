"""게임 판정을 변경하지 않는 DDS 그래프 연결 진단 문자열을 만든다."""

from rclpy.qos import qos_check_compatible, QoSCompatibility


def _text(value, limit=160):
    """엔드포인트 문자열을 한 줄의 제한된 길이로 표시한다."""
    text = ' '.join(str(value).split())
    return text if len(text) <= limit else text[:limit] + '…'


def _endpoint_text(endpoint):
    """같은 이름의 노드도 GID로 구분할 수 있게 요약한다."""
    namespace = endpoint.node_namespace.rstrip('/')
    name = _text(f'{namespace}/{endpoint.node_name}')
    qos = endpoint.qos_profile
    reliability = getattr(qos.reliability, 'name', str(qos.reliability))
    durability = getattr(qos.durability, 'name', str(qos.durability))
    gid = _text(bytes(endpoint.endpoint_gid).hex(), 64) or 'unknown'
    type_hash = _text(getattr(endpoint, 'topic_type_hash', 'unknown'), 22)
    return (f'{name}(type={_text(endpoint.topic_type)}, '
            f'QoS={reliability}/{durability}/depth={qos.depth}, '
            f'gid={gid}, type_hash={type_hash})')


def _writers(node, endpoint, kind, expected_type, request_qos=None):
    """발행자 탐색과 입력 QoS 검사를 수행하고 실패를 진단 결과로 돌린다."""
    try:
        topic = endpoint.topic_name
        writers = node.get_publishers_info_by_topic(topic)
        details = [_endpoint_text(writer) for writer in writers[:4]]
        if len(writers) > 4:
            details.append(f'외 {len(writers) - 4}개')
        result = f'{kind}={topic} 발견 발행자={len(writers)} [{"; ".join(details)}]'
        problems, notes = [], []
        if kind == 'observation' and not writers:
            problems.append('관측 발행자 미발견: 노드·domain·discovery·remap 확인')
        if len(writers) > 1:
            hint = ('중복 localizer·rosbag 재생 및 source·시각 충돌 확인'
                    if kind == 'observation' else '복수 manager·가짜 manager·rosbag 재생 확인')
            problems.append(f'복수 {kind} 발행자: {hint}')
        wrong_types = sum(writer.topic_type != expected_type for writer in writers)
        if wrong_types:
            problems.append(f'메시지 타입 불일치={wrong_types}, 필요={expected_type}')
        if request_qos is not None:
            mismatches, unknown = [], []
            for writer in writers:
                compatibility, reason = qos_check_compatible(writer.qos_profile, request_qos)
                name = f'{writer.node_namespace.rstrip("/")}/{writer.node_name}'
                detail = _text(f'{name}: {reason}')
                if compatibility == QoSCompatibility.ERROR:
                    mismatches.append(detail)
                elif compatibility == QoSCompatibility.WARNING:
                    unknown.append(detail)
            if mismatches:
                problems.append(f'QoS 비호환={len(mismatches)} [{"; ".join(mismatches[:4])}]')
            if unknown:
                # 구독 객체에 SYSTEM_DEFAULT가 남아 있으면 정상 연결도 미확정이다.
                notes.append(f'QoS 호환 미확정={len(unknown)} [{"; ".join(unknown[:4])}]')
        findings = problems + notes
        return result + ('; ' + '; '.join(findings) if findings else ''), bool(problems)
    except Exception as exc:
        # 그래프 API/RMW 오류가 잡힘 판정이나 상태 발행을 중단시키지 않는다.
        return f'{kind} 그래프 조회 실패: {type(exc).__name__}: {_text(exc)}', True


def _matched(endpoint, kind, method):
    """연결 수 조회 실패를 0으로 잘못 표시하지 않는다."""
    try:
        count = getattr(endpoint, method)()
        detail = f'{kind} 연결 수={count}'
        if count == 0:
            detail += ' (연결 없음)'
        return detail, count == 0
    except Exception as exc:
        return f'{kind} 연결 수=unknown ({type(exc).__name__}: {_text(exc)})', True


def _state_writer(node, publisher):
    """Jazzy는 publisher GID API가 없어 유일한 노드명·namespace 후보만 사용한다."""
    try:
        writers = node.get_publishers_info_by_topic(publisher.topic_name)
        candidates = [writer for writer in writers
                      if writer.node_name == node.get_name()
                      and writer.node_namespace == node.get_namespace()]
        if len(candidates) == 1:
            return candidates[0], ''
        return None, f'로컬 발행 endpoint 후보={len(candidates)} (미발견 또는 동명 중복)'
    except Exception as exc:
        return None, f'로컬 발행 endpoint 조회 실패: {type(exc).__name__}: {_text(exc)}'


def _known_hash(endpoint):
    """미지원·미보고 해시는 스키마 불일치로 판단하지 않는다."""
    value = getattr(endpoint, 'topic_type_hash', None)
    if (value is not None and value.version > 0
            and len(value.value) == 32 and any(value.value)):
        return str(value)
    return None


def _state_readers(node, publisher):
    """상태 수신자 신원과 실제 발행 QoS의 호환성을 다른 조회와 독립적으로 검사한다."""
    try:
        topic = publisher.topic_name
        readers = node.get_subscriptions_info_by_topic(topic)
        details = [_endpoint_text(reader) for reader in readers[:4]]
        if len(readers) > 4:
            details.append(f'외 {len(readers) - 4}개')
        result = f'state={topic} 발견 구독자={len(readers)} [{"; ".join(details)}]'
        problems, notes = [], []
        if not readers:
            problems.append('state 구독자 미발견: 백엔드 실행·domain·discovery·remap 확인')
        expected_type = 'tob_interfaces/msg/GameState'
        wrong_types = sum(reader.topic_type != expected_type for reader in readers)
        if wrong_types:
            problems.append(f'state 구독 메시지 타입 불일치={wrong_types}, 필요={expected_type}')
        writer, lookup_note = _state_writer(node, publisher)
        if writer is None:
            # publisher.qos_profile은 생성 요청이다. 0인 기간과 SYSTEM_DEFAULT를
            # 그래프의 해석된 무한 기간과 비교하면 정상 연결도 ERROR가 된다.
            notes.append(f'state 발행 QoS·스키마 해시 미확정: {lookup_note}; '
                         '생성 요청 QoS의 기본값으로 비호환을 단정하지 않음')
        mismatches, unknown, schema_mismatches = [], [], []
        writer_hash = _known_hash(writer) if writer is not None else None
        for reader in readers:
            name = f'{reader.node_namespace.rstrip("/")}/{reader.node_name}'
            reader_hash = _known_hash(reader)
            if (writer_hash and reader_hash and writer_hash != reader_hash
                    and reader.topic_type == expected_type):
                schema_mismatches.append(
                    f'{name}: 발행={writer_hash}, 구독={reader_hash}')
            if writer is None:
                continue
            compatibility, reason = qos_check_compatible(writer.qos_profile, reader.qos_profile)
            detail = _text(f'{name}: {reason}')
            if compatibility == QoSCompatibility.ERROR:
                mismatches.append(detail)
            elif compatibility == QoSCompatibility.WARNING:
                unknown.append(detail)
        if mismatches:
            problems.append(f'state→구독자 QoS 비호환={len(mismatches)} '
                            f'[{"; ".join(mismatches[:4])}]')
        if unknown:
            notes.append(f'state→구독자 QoS 호환 미확정={len(unknown)} '
                         f'[{"; ".join(unknown[:4])}]')
        if schema_mismatches:
            problems.append(f'GameState 스키마 해시 불일치={len(schema_mismatches)} '
                            f'[{"; ".join(schema_mismatches[:4])}]; '
                            'tob_interfaces 소스·빌드·source 환경 확인 (수신 실패 확정 아님)')
        findings = problems + notes
        return result + ('; ' + '; '.join(findings) if findings else ''), bool(problems)
    except Exception as exc:
        return f'state 구독자 조회 실패: {type(exc).__name__}: {_text(exc)}', True


def connection_report(node, observation_subscription, state_publisher, event_publisher):
    """실제 연결과 복수 발행자를 읽기만 하고 (요약, 경고 여부)를 반환한다."""
    try:
        requested_qos = observation_subscription.qos_profile
    except Exception as exc:
        return f'관측 구독 QoS 조회 실패: {type(exc).__name__}: {_text(exc)}', True
    reports = [
        _writers(node, observation_subscription, 'observation',
                 'tob_interfaces/msg/TargetObservation', requested_qos),
        _matched(observation_subscription, 'observation 발행자', 'get_publisher_count'),
        _writers(node, state_publisher, 'state', 'tob_interfaces/msg/GameState'),
        _state_readers(node, state_publisher),
        _matched(state_publisher, 'state 구독자', 'get_subscription_count'),
        _writers(node, event_publisher, 'event', 'tob_interfaces/msg/GameEvent'),
        _matched(event_publisher, 'event 구독자', 'get_subscription_count'),
    ]
    summary = ' | '.join(report for report, _ in reports)
    summary += (' | 발견·연결 수는 전달 확인이 아님; 구독자에는 CLI/rosbag도 포함하며 '
                '백엔드 수신 확인을 대신하지 않음. '
                'UI HP는 state 수신 경로를 별도로 확인')
    return summary, any(warning for _, warning in reports)
