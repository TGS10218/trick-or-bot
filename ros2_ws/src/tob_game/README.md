# tob_game — 공통 레벨 게임 관리자

게임 규칙의 최종 판정자는 `game_manager`이다. 웹은 `GameState`로 상태를 표시하고
`GameCommand`로 명령을 요청한다. 이 패키지는 Nav2·속도 명령·위치추정·자동 복귀를
실행하지 않는다. 작업 기준 브랜치는 `development`이며 작업 시작 시 변경 사항은 없었다.
적용되는 `AGENTS.md`, 루트의 `PROJECT_CONTEXT.md`, `GAME_RULES.md`,
`LEVEL1_INTERFACES.md`는 없었다. `docs/interfaces.md`와 실제 `.msg`/`.srv`,
레벨 1의 기존 규칙을 공유하는 레벨 1~5를 지원한다.

**구현 파일과 역할**

| 파일 | 구현 내용 |
|---|---|
| `tob_game/level_loader.py` | `yaml.safe_load`, 필수·null·자료형·유한값·양수·uint16/uint32·중복 ID·레벨·우선순위 검증. 오류에 파일·키 포함 |
| `tob_game/rules.py` | ROS와 실제 시계 없이 거리, 사탕, 관측 기반 잡힘, 쿨다운, 탈출·실패 판정 |
| `tob_game/game_manager_node.py` | 입력 검증, 명령 전환, 시간 관리, 상태·이벤트 발행, 종료 기록 |
| `tob_game/round_logger.py` | 회차 ID별 한 번의 JSONL 기록 시도. 실패를 보고하고 결과 유지 |
| `config/levels/level1.yaml` | 웹·ROS·편집·시뮬레이션이 공유하는 게임 규칙·배치의 기준 원본 |
| `config/game_manager.yaml` | 난이도와 분리한 ROS 운영 파라미터 |
| `launch/game_manager.launch.py` | 게임 관리자 하나만 실행 |
| `setup.py`, `package.xml` | 실행 진입점·설정·launch 설치와 실제 의존성 |
| `test/` | 패키지 린터 및 직접 관측·출처 분리·잡힘 회귀 시험 |
| 저장소 `backend/test/` | 공통 파일·웹/ROS 값 일치·경로·회차 스냅샷·편집·mock·launch 구성 회귀 시험 |

**공통 레벨 원본과 웹 변환**

규칙·배치의 기준 원본은 `ros2_ws/src/tob_game/config/levels/level1.yaml`이다.
`level2.yaml`~`level5.yaml`은 같은 폴더의 `level1.yaml`을 `extends`로 상속하며
레벨 ID와 이름만 선언한다. 시간 240초를 포함한 기존 운영 수치와 좌표는 공유한다.
백엔드 표시 YAML에는 게임 규칙·배치를 복제하지 않는다.
백엔드는 이 패키지의 ROS 의존성 없는 `level_loader.py` 검증을 직접 재사용한다.

| 공통 키 | 기존 웹·mock 호환 형식 |
|---|---|
| `level`, `name` | `lv`, `name` |
| `rules.time_limit_s`, `rules.initial_hp` | `time_limit_s`, `hearts` |
| `rules.candy.pickup_radius_m` | `pick_radius_m` |
| `layout.start_poses.pumpkin/boo` | `pumpkin_start/boo_start`, `yaw_rad` → `yaw` |
| `layout.candies[].id/position.x/position.y` | `candies[].id/x/y` |
| `layout.exit_zone.position`, `radius_m` | `gate.x/y`, `gate_enter_r` |

`backend/config/level1.yaml`에는 공통 경로·표시 지도·영상/화면 설정·문 그림 방향과 mock 전용
순찰선만 남긴다. 잡힘 규칙과 동시 판정 우선순위는 공통 파일에 유지한다.
`gate_front_m`, `gate_zone_r`, `gate_dwell_s`는 설정과 판정에서 제거했다.
API/WS의 관련 필드는 대기 없음과 공통 탈출 반경에서 파생하는 화면 호환용이다.
실제 모드의 기존 `RosBridge.remote_game` 상태 동기화와 START/RESET 연결은 유지한다.

백엔드가 서버 시작 때 읽은 설정과 GameManager가 START 때 읽은 설정은 회차 중 고정한다.
변경은 회차 종료 후 하고 서버를 재시작한 다음 새 회차를 시작한다. 서버는 설정 변경 상태에서
START를 거절하며 `/api/session`도 디스크를 다시 읽지 않는다.
경로 우선순위·소스/설치본 선택·다른 컴퓨터 배포·편집 도구 실행은
[루트 README의 공통 레벨 설정](../../../README.md#공통-레벨-설정)을 따른다.
실제 Boo 영상 frame_id, 입력 유효기간, 지도 정렬은 현장 확인 대상이다.

**적용 규칙과 경계**

- 판정 순서는 사탕 획득 → 피격 → 최종 결과이다. 반경과 잡힘 거리의 경계는 `<=`,
  잡힘 지속시간과 제한시간의 경계는 `>=`이다. 하트 소진과 시간 초과가 함께이면
  실패 사유는 `하트 소진`이다. 성공·실패 동시 성립에는 레벨의 `failed`/`cleared` 우선순위를 적용한다.
- 사탕 ID당 회차에서 한 번 획득한다. 마지막 사탕을 얻은 주기에 탈출존 안이면 즉시 성공한다.
  문 열림·대기·재진입 조건은 없다.
- 잡힘은 허용 출처의 새 관측, `detected`, `map_valid`, 유효한 원본·결합 위치 시각,
  지도 좌표와 거리로 판정한다. Boo의 CHASE·suspicion이나 실제 두 위치만으로 잡힘을 추가하지 않는다.
- 새 관측의 원본 시간 간격과 실제 RUNNING 시간 간격 중 작은 값만 누적한다.
  같은 관측의 타이머 재사용은 누적과 반복 피격을 만들지 않는다. 나노초로 합산한다.
  관측 단절·만료·무효·거리 초과는 잡힘 누적을 지운다.
- 피해 이후 하트는 0 이상으로 제한한다. 누적을 지우고 쿨다운이 끝난 뒤 새 관측부터
  `hold_s`를 다시 채운다. 쿨다운 중 들어온 관측은 이후 누적의 시작점으로 재사용하지 않는다.
- PAUSED에서는 게임 시간·잡힘 누적·쿨다운을 동결하고 모든 게임 판정을 중단한다.
  재개 전후 시간 간격은 잡힘에 더하지 않는다. 재개 후 새 관측을 기다리는 동안 보존하되,
  아래 관측·수신 만료시간을 넘기면 이전 누적을 지운다.
- 종료 이후 하트·사탕·경과시간·최종 결과는 동결한다. 종료 사건과 JSONL 기록은 한 번이다.
  RESET은 결과 사건이나 결과 로그를 만들지 않는다.

**웹캠 위치 제보 연동 계약**

GameManager는 `/tob/target/observation`의 허용된 Boo 직접 관측만 잡힘에 사용한다.
`observation_sources: [boo_camera]`와 실제 Boo 영상의 `observation_frame_ids`를 유지하며,
웹캠 출처·프레임을 이 설정에 추가하지 않는다. 다른 출처가 기존 토픽에 잘못 들어오면
수신 처리 시작에서 무시하여 유효한 Boo 표본·수신 시각·원본 시각 순서 기록·잡힘 누적을
덮어쓰지 않는다. 허용된 Boo 출처의 정상적인 `detected=false`는 계속 처리하여 누적을 끊는다.
원본 시각과 수신 최신성에 따른 만료, START·RESUME 이후 새 관측 조건도 유지한다.

| 구분 | 토픽·타입·출처 | 책임과 현재 구현 상태 |
|---|---|---|
| Boo 직접 관측 | `/tob/target/observation`, `tob_interfaces/msg/TargetObservation`, `boo_camera` | 기존 탐지·위치 결합 경로 구현됨. GameManager 잡힘 판정과 Boo 직접 관측 처리에 사용 |
| 웹캠 위치 제보 | `/tob/target/webcam_observation`, 같은 `TargetObservation`, 예: `webcam_1`, `webcam_2` | 이번에 제안하는 별도 계약. 현재 웹캠 발행·Boo 별도 구독은 구현되지 않음 |

현재 `webcam_detector_node.py`, `webcam_localizer_node.py`, `camera_mapping.yaml`은
구현 지침만 있으며, `perception.launch.py`는 Boo 탐지·위치 결합 경로만 실행한다.
별도 토픽의 웹캠 제보를 받기 위한 GameManager 구독자·중계·이동 명령은 추가하지 않는다.
사탕·탈출 등 게임 위치 판정은 기존 `/tob/pumpkin/pose`를 계속 사용한다.

승현님에게 전달할 발행 계약:

- 웹캠은 제안한 별도 토픽에 카메라별 고유 `source`로 발행한다. `boo_camera`로 위장하거나
  기존 직접 관측 토픽으로 합치지 않는다. `header`에는 원본 촬영 시각과 실제 카메라 프레임을 유지한다.
- `target_position`은 Boo/Nav2가 사용하는 지도에 정렬된 미터 단위 좌표와 그 좌표의 원본 시각을
  담는다. 현재 공통 레벨 프레임은 `map`이지만 이름 일치만으로 지도 정렬이 보장되지는 않는다.
- 미탐지는 `detected=false`, 좌표 변환 실패는 `map_valid=false`로 알린다. 과거 위치의 stamp를
  현재 시각으로 바꿔 새 관측으로 발행하지 않는다. 발행 주기·허용 지연·시계 동기화·QoS는
  제어 담당자와 맞춘다. 기존 직접 관측 QoS는 RELIABLE / VOLATILE / KEEP_LAST / depth=1이다.
- **거리 의미는 추가 합의가 필요하다.** 현재 `TargetObservation.msg`는 `map_valid`를 감지와
  두 로봇 위치가 모두 유효한 상태, `distance_m`을 두 로봇 위치 기준점 사이의 평면 거리로 정의한다.
  웹캠 좌표만으로 이 조건을 충족한다고 가정하지 않는다. 웹캠-대상 거리나 기본값 0을 Boo-펌킨
  거리로 사용하지 말고, 유효한 Boo 지도 위치와의 거리 계산 주체 및 거리 미제공 시 처리를
  제어·인터페이스 담당자와 확정해야 한다. 메시지 정의는 이번 작업에서 변경하지 않는다.

Boo 제어 담당자에게 전달할 처리 요구사항:

- 웹캠 토픽을 별도로 구독하고 직접 관측과 분리하여 보관·검증한다. 카메라별 출처, 감지·지도 유효성,
  프레임·유한 좌표·원본 시각·수신 최신성·순서를 검사한다. 여러 웹캠의 선택 기준, 직접 관측 우선권,
  만료·미탐지·충돌 시 목표 해제/전환 정책은 `tob_control`에서 정한다.
- 선택한 웹캠 제보를 접근·수색 목표로 쓰고, Boo의 직접 재발견을 기존 의심·추격 처리에 연결한다.
  현재 `_seen_point()` 결과는 FSM 의심도와 `_capture_tick()`에 함께 전달되므로
  `accepted_sources`에 웹캠을 추가하거나 기존 `seen`에 섞는 것만으로 연동하지 않는다.
  웹캠 발견만으로 의심도·잡힘 누적·하트 감소를 만들지 않는다.
- Nav2 목표 생성·취소, 접근 거리, 재계획은 제어 계층 책임이다. RUNNING·유효한 안전 허가에서만
  이동하고, PAUSE·RESET·종료·상태 만료에는 취소한다. 회차 변경·재개 시 과거 웹캠 제보와 목표를
  재사용하지 않는 처리도 필요하다. GameManager는 이동 명령을 발행하지 않는다.

**명령 계약**

| 요청 | 조건 및 처리 |
|---|---|
| START=0 | READY·CLEARED·FAILED, `level=1~5`, `round_id=''`. 설정 재로딩과 두 로봇 위치·안전 허가 검증 후 UUID 생성. 이전 관측·누적·쿨다운·결과 초기화 |
| PAUSE=1 | RUNNING, 현재 round_id 일치. 명령 시각까지 게임 시간만 반영하고 PAUSED. 서비스에서는 사탕·피격·승패를 새로 판정하지 않음 |
| RESUME=2 | PAUSED, 현재 round_id 일치. 두 위치·안전 허가 재검사. 새 관측과 결합 위치 모두 재개 시각 이후여야 함 |
| RESET=3 | 회차가 남아 있으면 종료 상태를 포함해 현재 round_id 일치. READY·빈 ID·빈 회차 데이터로 초기화. 회차가 없으면 빈 ID |

서비스 주석의 `level`은 START에만 사용하므로 나머지 요청에서는 무시한다.
최초 및 종료 후 새 START 모두 빈 `round_id`를 요구하는 것으로 해석했다.
RUNNING·PAUSED의 START는 회차를 덮어쓰지 않는다. 거절 응답은 회차를 변경하지 않으며
현재 phase·round_id와 구체적인 이유를 반환한다. 수락·거절 모두 상태를 즉시 발행한다.
PAUSE 직전에 제한시간에 도달해도 명령 자체는 판정하지 않으므로 재개 후 첫 판정에서 처리한다.

`accepted=true`는 실제 로봇 정지 완료를 뜻하지 않는다. PAUSE·RESET·종료 상태를 받은
제어 계층이 Nav2 취소·속도 차단·오래된 명령 폐기를 수행해야 한다.

**추가한 운영 정책과 초기 파라미터**

아래 값은 실측값이 아닌 초기 구현값이다. 실행할 때 ROS 파라미터로 지정하며,
노드 실행 중에는 읽기 전용이다. 레벨은 START마다 다시 읽고 진행 회차는 스냅샷을 유지한다.
`level_path`/`TOB_LEVEL_PATH`가 가리키는 설정을 카탈로그 기준으로 사용한다.
START의 레벨이 그 파일의 `level`과 같으면 해당 파일을 사용하고, 다르면 같은 디렉터리의
`levelN.yaml`을 읽는다. 요청 ID와 파일의 `level`이 다르거나 파일이 없으면 거절한다.
선택한 설정은 위치·안전·시계 준비 검사까지 통과한 뒤에만 적용한다. 진행 중 또는 일시정지 중
레벨 전환은 거절하며, 이 선택은 시작 위치 재적용이나 AMCL·이동 명령을 실행하지 않는다.

| 파라미터 | 기본값 | 용도 |
|---|---|---|
| `tick_period_s` | 0.05초 | 판정 주기 |
| `state_period_s` | 0.1초 | 모든 phase의 GameState 주기 발행 |
| `pose_timeout_s` | 0.5초 | 위치 및 결합 목표 위치의 원본 시각 최신성 |
| `observation_timeout_s` | 0.5초 | 관측 원본 시각 최신성·재개 관측 대기 상한 |
| `receive_timeout_s` | 0.5초 | 단조 시계로 검사하는 수신 중단 |
| `future_tolerance_s` | 0.05초 | 원본 미래 시각 허용 범위 |
| `observation_position_skew_s` | 0.2초 | 관측과 결합 위치의 원본 시각 차이 |
| `safety_max_valid_for_s` | 1.0초 | 안전 허가 기간 상한 |
| `max_clock_step_s` | 1.0초 | 연속 콜백에서 허용하는 ROS 시계 도약 |
| `observation_sources` | `[boo_camera]` | 잡힘 판정에 허용된 Boo 직접 관측 출처. 웹캠은 추가하지 않음 |
| `observation_frame_ids` | `[oakd_rgb_camera_optical_frame]` | Boo OAK-D 실물 관측에서 확인한 원본 영상 좌표계. 카메라 구성이 바뀌면 실제 header.frame_id와 일치하도록 변경 |
| `level_path` | `levels/level1.yaml` | launch에서는 실제 `params_file`의 부모 기준. `TOB_LEVEL_PATH` 또는 명시한 절대 경로로 원본 선택 |
| `result_log_path` | `~/.local/state/tob_game/rounds.jsonl` | 운영 JSONL. 확장 후 절대 경로 필요 |

- 게임 시간은 ROS clock을 사용한다. `use_sim_time`을 지원한다. 원본 메시지 stamp를
  현재 시각으로 바꾸지 않는다. 영 시각, 과도한 미래 시각, 빈·다른 좌표계,
  NaN/무한 좌표·음수/비유한 거리를 판정에서 제외한다.
- 수신 중단 검사는 `time.monotonic()`이다. 판정·상태 타이머는 STEADY_TIME이므로
  `/clock`이 멈춰도 상태 발행·입력 만료 검사를 계속한다. 게임 시간은 진행하지 않는다.
- 채택한 원본 stamp의 최댓값을 토픽별로 보존한다. 중복·역순 입력은 수신 시간을 갱신하지 않는다.
  허용된 출처에서 더 새로운 무효 관측을 받으면 타이머 사이에서도 잡힘 연속성을 끊는다.
  허용되지 않은 출처는 표본과 원본 시각 기록을 변경하기 전에 무시한다.
- SafetyState는 토픽과 `robot_id` 일치, 이동 허가, 유한한 양수·상한 이하 `valid_for_s`,
  원본 시각과 단조 수신 경과시간을 모두 확인한다. 안전 header에 좌표계는 요구하지 않는다.
- START·RESUME에는 두 로봇의 위치와 안전 허가를 요구한다. BooState로 확인할 준비 조건은
  정의되어 있지 않아 구독하지 않는다. 설정 시작점과 실제 로봇 위치의 일치·Nav2 준비 여부는
  이 메시지들로 보장하지 않으며, 로봇 이동·AMCL 초기화를 실행하지 않는다.
- RUNNING 중 위치·관측이 무효이면 그 입력을 쓰는 판정만 중단한다. 게임 시간은 계속 간다.
  안전 차단만으로 자동 PAUSED·FAILED를 만들거나 자동 재개하지 않는다.
- ROS 시계 역행 또는 상한을 넘는 도약은 그 구간을 게임 시간에 더하지 않는다.
  입력·원본 시각 기준·잡힘 누적을 지우고 새 시간축의 새 입력을 기다린다.
  기존 게임 시간과 남은 쿨다운은 보존한다. 자동 상태 전환은 없다.
  이 정책은 실제 장시간 executor 중단도 제외할 수 있으므로 운영 시 부하와 상한을 검토해야 한다.
- `load_level(relative_path, config_file=absolute_path)`는 전달한 설정 파일의 부모를 사용한다.
  launch는 실제 `params_file` 경로를 알아서 상대 경로를 절대 경로로 바꿔 노드에 전달한다.
  직접 `ros2 run`은 파라미터 YAML 위치를 모르므로 상대 경로를 설치된 기본 설정 기준으로 해석한다.
  외부 YAML을 직접 전달한다면 절대 `level_path`도 지정한다. 선택한 절대 경로는 로그에 남는다.
  현재 레벨 스키마에는 지도 파일 경로가 없으며 게임 매니저는 지도 파일을 열거나 변환하지 않는다.
- 결과는 `round_id`, `level`, `ended_at_ros_ns`, 최종 phase·reason·elapsed_s·hp·획득 ID만 기록한다.
  종료 시각은 ROS 시간축의 나노초이며 벽시계 날짜로 꾸미지 않는다. 동일 프로세스에서 회차별
  한 번만 기록을 시도한다. 새 회차는 새 UUID를 사용한다. 실패 시 로그를 남기며 재시도·종료 사건
  반복·결과 변경을 하지 않는다. 프로세스 재시작 후 진행 회차 복구 기능은 없다.
  기본 경로는 소스 밖이고 알려진 패키지 소스·설치 경로에는 저장을 거절한다.

**현재 코드와 문서의 충돌, 담당자 연결 작업**

보호 영역은 수정하지 않았다. 아래 작업이 끝나기 전에는 패키지 테스트 통과를 실물 운용 완료로
해석하지 않는다.

| 파일·담당 | 현재 상태·충돌 | 필요한 연결과 이유 |
|---|---|---|
| `docs/interfaces.md` 담당 표 및 기존 메시지 주석 | 이전 담당 구분 | 최신 담당은 주은: Pumpkin 제어, 원호: Boo FSM·Nav2, 게임 매니저 담당: 규칙·결과 |
| `tob_localization/.../robot_pose_node.py` | TF 기반 지도 위치 발행과 원본 시각·유한 좌표·만료 검사가 구현됨 | 두 로봇의 TF·지도 정렬·시계 및 실제 발행 연결 확인 |
| `tob_localization/.../target_localizer_node.py` | Boo 탐지에 두 로봇의 지도 위치를 결합해 목표 위치·평면 거리를 발행 | 원본 영상/위치 시각과 현장 지연 확인. 웹캠 발행 경로는 위 별도 계약으로 구현 필요 |
| `tob_control/.../boo_controller_node.py`, `boo_fsm.py`, `config/control.yaml` — 원호 | 직접 관측 구독·FSM·Nav2·GameState/안전 허가 연동 구현됨. 허용 출처는 `boo_camera`뿐 | 웹캠 별도 구독·관측 선택·접근/수색 처리는 위 계약에 따라 추가 필요. 실제 이동·취소 검증은 별도 |
| `tob_control/.../pumpkin_controller_node.py` — 주은 | 게임 상태와 실제 정지의 연결 검증이 필요 | PAUSE·READY·종료·상태 만료 및 안전 차단에서 속도 요청 중지·오래된 키 입력 폐기 |
| `tob_safety` | 안전·속도 차단 기능은 이 작업 범위 밖 | 두 SafetyState를 지정한 ID·기간·원본 시각으로 발행. 실제 차단·안전 메시지 만료·종료 연동 검증 |
| `backend/app/levels.py`, `backend/config/level1.yaml` — 웹 | 공통 원본 검증·호환 변환 구현 | 백엔드와 GameManager 로그의 실제 선택 경로 및 배포 커밋 확인 |
| `backend/app/bridge/ros_bridge.py` — 웹 | 기존 GameState/GameEvent 구독·GameCommand 클라이언트 구현 유지 | 실물 입력과 함께 START/RESET·거절 이유·상태 표시 확인 |
| `backend/app/game.py` — 웹 | 실제 모드는 GameState를 따르고 mock만 자체 판정. 대기 조건 제거 | HP·시간·획득 ID·탈출·결과의 실제 화면 연동 확인 |
| `backend/tools/pick_candies.py` — 배치 도구 담당 | 공통 중첩 layout 갱신·ID 보존·저장 전 검증 구현 | GUI 클릭·저장 후 현장 좌표 확인 |
| `tob_bringup/launch/game.launch.py`, `perception.launch.py` | game은 GameManager 단독 launch를 포함하며, perception은 Boo 관측 경로만 실행 | 웹캠 노드·보정 설정 실행 연결은 통합 담당자가 추가 필요 |

상태·위치·관측·안전 QoS는 RELIABLE / VOLATILE / KEEP_LAST / depth=1,
사건은 같은 정책의 depth=10이다. 문서 권장값을 적용했으며 기존 실물 발행·구독 노드가
연결이 모두 검증된 것은 아니므로 실제 상대와 호환되었다고 보고할 수 없다.

Boo 지도는 `backend/maps/holloween_boo.yaml`(origin `[-4.859, -4.126, 0]`),
Pumpkin 지도는 `backend/maps/holloween_pumpkin.yaml`(origin `[-5.015, -2.364, 0]`)이며
서로 다른 파일을 유지했다. 두 `frame_id=map`이나 YAML origin 차이만으로 물리적 정렬을
판정하거나 좌표 변환을 생성하지 않았다. 공통 기준점·방향·로봇 위치 기준 프레임과 시계 동기화는
운영 전에 확인해야 한다. 이 확인 전에는 관측의 로봇 간 거리 정확성을 보장하지 않는다.

**빌드·실행·명령 확인**

```bash
export TOB_REPO=/home/may/trick_or_bot/Trick_or_Bot
export TOB_LEVEL_PATH="$TOB_REPO/ros2_ws/src/tob_game/config/levels/level1.yaml"
cd "$TOB_REPO/ros2_ws"
source /opt/ros/jazzy/setup.bash
colcon build --packages-select tob_interfaces tob_game
source install/setup.bash

# 게임 매니저만 실행한다. 백엔드와 동일한 소스 원본을 명시한다.
ros2 launch tob_game game_manager.launch.py level_path:="$TOB_LEVEL_PATH" use_sim_time:=false

# launch 대신 직접 실행할 때:
# ros2 run tob_game game_manager --ros-args -p level_path:="$TOB_LEVEL_PATH"

# 별도 레벨은 절대 경로로 지정한다.
# ros2 launch tob_game game_manager.launch.py level_path:=/절대경로/level1.yaml
# ros2 run tob_game game_manager --ros-args -p level_path:=/절대경로/level1.yaml
```

설정이 유효해도 두 로봇 위치·안전 입력이 없으면 START를 거절한다.
테스트 때문에 실제 로봇용 안전 허가를 임의로 만들지 않는다.
다른 터미널에서 동일한 workspace 환경을 읽은 뒤 확인한다.

```bash
ros2 topic echo /tob/game/state
ros2 topic echo /tob/game/event
ros2 topic info -v /tob/game/state
ros2 service call /tob/game/command tob_interfaces/srv/GameCommand \
  "{command: 0, level: 1, round_id: ''}"

# START 응답 또는 GameState에서 받은 실제 ID로 교체한다.
TOB_ROUND_ID='응답의-round_id'
ros2 service call /tob/game/command tob_interfaces/srv/GameCommand \
  "{command: 1, level: 0, round_id: '${TOB_ROUND_ID}'}"
ros2 service call /tob/game/command tob_interfaces/srv/GameCommand \
  "{command: 2, level: 0, round_id: '${TOB_ROUND_ID}'}"
ros2 service call /tob/game/command tob_interfaces/srv/GameCommand \
  "{command: 3, level: 0, round_id: '${TOB_ROUND_ID}'}"
# 먹어 둔 모래시계 사용 (RUNNING에서만 수락, 웹에서는 숫자 1 키)
ros2 service call /tob/game/command tob_interfaces/srv/GameCommand \
  "{command: 4, level: 0, round_id: '${TOB_ROUND_ID}'}"
```

**실제 게임에서 HIT·HP가 반영되지 않을 때**

Boo의 `[잡힘 조건 충족]`은 Boo 자체 계산이며 manager의 판정·HIT 발행 증거가 아니다.
manager는 관측을 검증한 뒤 HP를 차감하고 `/tob/game/event`와 `/tob/game/state`를 발행한다.
웹의 HP 표시는 `GameState.hp`를 따른다. 아래 진단은 원인을 구분하기 위한 것이며,
현장에서 발생한 HP 미차감 문제가 해결되었다는 뜻은 아니다.

2026-10-13 실물 로그에서는 `RUNNING hp=3`인 동안 원본 관측 프레임이
`oakd_rgb_camera_optical_frame`인데 기존 허용 목록은 `camera_optical_frame`이어서
관측을 계속 제외했다. 기본 YAML과 직접 실행 기본값을 실제 프레임으로 맞췄다.
`target_position.header.frame_id: map`은 별도의 지도 좌표계이므로 변경하지 않는다.
파라미터는 읽기 전용이므로 설치된 설정을 빌드한 뒤 manager를 재시작해야 적용된다.
프레임을 맞춰도 유효한 관측이 레벨의 거리·유지시간 조건을 만족해야 HIT가 발생한다.
레벨 1은 0.7m 이내에서 2초 유지이며, 미탐지·시각 차이 초과·거리 초과는 누적을 끊는다.

같은 로그에서 백엔드의 `/tob/game/state` 타입 해시는 manager와 달랐다.
타입 이름이 같아도 메시지 정의가 다른 것이므로 backend PC의 소스를 같은 버전으로 맞추고
`tob_interfaces`를 재빌드한 뒤 해당 workspace의 `install/setup.bash`를 source하여
백엔드 프로세스를 재시작한다. `git pull`이나 새 터미널의 source만으로 이미 실행 중인
백엔드가 로딩한 메시지 정의는 바뀌지 않는다. 타입 일치 후에도 같은 round의 HP를
backend PC에서 실제로 수신하는지 확인해야 한다.

기존 manager를 종료하고, 수정된 코드를 실제 manager 실행 PC에 반영한 뒤 빌드·재시작한다.
ROS_DOMAIN_ID·RMW·Discovery Server 설정은 팀에서 사용 중인 환경을 그대로 적용한다.

```bash
cd ~/trick_or_bot/Trick_or_Bot/ros2_ws
source /opt/ros/jazzy/setup.bash
colcon build --packages-select tob_game
source install/setup.bash

ros2 launch tob_bringup game.launch.py \
  level_path:="$HOME/trick_or_bot/Trick_or_Bot/ros2_ws/src/tob_game/config/levels/level1.yaml" \
  2>&1 | tee /tmp/tob_game_manager.log
```

진단 코드 적용에는 `params_file` 추가가 필요 없다. 생략하면 설치된 기본
`game_manager.yaml`을 읽는다. 다른 YAML을 명시해도 관측 검사를 우회하지 않으며,
내용이 같으면 판정도 같다. 시작 로그의 실제 적용 설정·코드/패키지/레벨 경로와
ROS 환경을 확인하여 다른 workspace의 설치본 실행이나 PC별 설정 차이를 구분한다.

| 로그 | 확인할 내용과 다음 행동 |
|---|---|
| `[게임 명령]` | START/RESUME 수락·거절과 이유. READY 또는 PAUSED이면 먼저 시작·재개가 수락되었는지 확인한다. 위치·안전 입력의 준비 검사 실패도 이 로그로 구분한다. |
| `[게임 진단]` | phase·회차·HP와 관측 `rx_total`/`stored_total`, 마지막 원본 입력의 수신 경과·source·frame을 본다. `rx_total`이 증가하지 않으면 토픽 수신 경로를, 증가하지만 저장되지 않으면 입력 거부 사유를 확인한다. 저장은 최종 판정 통과를 뜻하지 않는다. |
| `[잡힘 관측 제외]` | 출처·카메라 frame·감지·map_valid, zero/잘못된 stamp·미래/만료·중복/역순, START/RESUME 이전 관측, 목표 frame·시각 차이, 비유한 좌표·음수/비유한 거리 등 적용되는 검사 결과를 실제 값과 허용값으로 확인한다. |
| `[잡힘 판정]` | 거리 초과, 유지시간 부족, 이미 사용한 stamp, 쿨다운을 구분한다. 유효한 관측이어도 이 조건 때문에 HIT가 없을 수 있다. 거리·누적시간·남은 쿨다운을 현재 레벨 규칙과 비교한다. |
| `[잡힘 누적 초기화]` | 사라진 이전 누적시간과 사유를 확인한다. 타이머 사이에 짧은 미탐지·무효 입력이 끼어도 연속 조건은 끊길 수 있다. |
| `[게임 시계]` | ROS 시계 정지·역행·도약과 판정 콜백 지연을 구분한다. `use_sim_time`, `/clock`, PC 간 시각 차이, 실행 PC 부하를 확인한다. 수신 경과는 단조 시계이고 원본 stamp는 ROS 시계다. |
| `[ROS 연결 진단]` | 관측 발행자·QoS, 상태 구독 노드·타입·QoS, 상태/사건 연결 수, 중복 발행자를 확인한다. manager가 요구하는 RELIABLE과 발행자 QoS가 맞는지, 실제 manager 외 진단 노드도 상태를 발행하는지 확인한다. |
| `[HIT 발행]` + `[HP 상태 발행]` | 같은 round의 HIT 및 HP 감소가 함께 기록되면 manager의 발행 경계까지 진행된 것이다. 이후 PC3에서 같은 round의 `/tob/game/state.hp`를 수신하는지, 백엔드와 UI가 그 상태를 반영하는지 확인한다. |
| `[게임 발행 실패]` | `publish()` 예외가 발생한 실제 토픽·사건·manager 내부 HP를 확인한다. 성공 발행 로그와 구분하며, 예외를 숨기지 않는다. |

진단 요약과 같은 원인의 로그는 2초, ROS 연결 조회는 10초 주기로 제한한다.
반복 로그는 제한되어 출력되므로 한 줄만 보지 말고 START 전부터 문제가 발생한 뒤까지의
전체 파일을 보관한다. PC3에서도 같은 ROS 환경으로 아래 읽기 전용 명령을 실행하면
manager 로그의 회차·HP와 수신값을 비교할 수 있다.

```bash
ros2 topic echo /tob/game/state
ros2 topic info -v /tob/target/observation
ros2 topic info -v /tob/game/state
```

그래프에서 발행자가 0개이면 해당 manager에서 발견되지 않았다는 뜻이다. 노드 미실행,
domain/discovery/network 설정 중 어느 것이 원인인지는 그것만으로 확정할 수 없다.
발행자·구독자가 보이거나 `publish()`가 호출되어도 원격 수신·UI 표시까지 보장하지 않는다.
프레임 이름 `map`이 같아도 두 로봇의 지도가 실제로 정렬되었다는 증거는 아니다.
또한 localizer의 `map_valid=true`는 manager의 더 엄격한 시각·시각 차이 검사를
통과했다는 뜻이 아니다. 허용시간·출처·프레임을 무작정 완화하지 말고 측정값을 확인한다.
위치·안전 입력은 manager의 START/RESUME 준비 검사에 쓰이며, RUNNING 중 잡힘은
검증된 관측으로 판단한다. 실제 게임 네트워크에 가짜 관측·상태·안전 허가를 발행하여
진단하지 않는다. 오프라인 메서드 시험은 아래 검증 명령을 사용한다.

**검증 명령과 범위**

공통 설정 통합 시험은 운영 YAML을 수정하지 않는 fixture를 사용한다. ROS 없는 venv에서
백엔드 의존성과 pytest/httpx를 설치한 뒤 실행할 수 있다.

```bash
cd /home/may/trick_or_bot/Trick_or_Bot
backend/.venv/bin/pip install -r backend/requirements.txt pytest httpx
backend/.venv/bin/python -m pytest -q backend/test/test_shared_level.py

# ROS Jazzy와 빌드한 패키지를 source한 터미널: launch 객체만 검사
python3 -m pytest -q backend/test/test_launch_config.py

# 같은 ROS 환경에서 실제 메시지와 관리자 메서드 검사 (노드·DDS 실행 없음)
python3 -m pytest -q ros2_ws/src/tob_game/test/test_game_manager_observation.py \
  ros2_ws/src/tob_game/test/test_game_manager_diagnostics.py \
  ros2_ws/src/tob_game/test/test_capture_diagnostics.py \
  backend/test/test_game_manager_levels.py

# 기존 ROS 패키지 린터
cd ros2_ws
colcon test --packages-select tob_game --event-handlers console_direct+
colcon test-result --verbose
```

`backend/test`는 설정 해석·검증 오류·웹/ROS 값 전달·세션 스냅샷·실제 모드의 자체 판정 생략·
mock 즉시 탈출·편집 저장·시뮬레이션 스폰/AMCL 구성 경계를 검사한다.
`tob_game/test/test_game_manager_observation.py`는 잘못 유입된 웹캠 출처의 무시,
Boo 관측 보존·잡힘·미탐지·만료와 회차/재개 경계를 실제 ROS 메시지로 검사한다.
`test_game_manager_diagnostics.py`는 미수신·입력 거부·다중 오류·시계 정지·누적 초기화와
명령/발행 진단을, `test_capture_diagnostics.py`는 모의 그래프에서 미발견·중복 노드·QoS·
구독자 조회 실패를 검사한다.
이 메서드 시험은 ROS 노드나 DDS를 실행하지 않으므로 토픽 전달·QoS 호환을 검증하지 않는다.
Gazebo·Tk GUI·실물 이동·Nav2 취소·안전 정지·지도 정렬·현장 지연은 별도 수동 확인 대상이다.
