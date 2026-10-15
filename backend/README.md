# Trick or Bot — 게임 서버 (backend)

## 1. 소개

브라우저와 ROS 2 로봇 사이에서 **게임 한 판을 진행하고 결과를 화면에 알려 주는 FastAPI 서버**입니다.

- **ROS 모드(기본):** 판정은 ROS `game_manager`가 하고, 서버는 결과를 화면으로 옮기고 명령을 전달합니다.
- **mock 모드(`MOCK=1`):** 로봇 없이 서버가 직접 판정하고, 가짜 로봇이 움직이고 영상을 만듭니다.

```
브라우저 ──REST / WebSocket──▶ main.py ─▶ Game · Teleop · VideoHub · Admin
                                              │
                                              ▼ Bridge (base.py)
                                   MockBridge  |  RosBridge ─▶ ROS 2
```

## 2. 동작 흐름

**① 게임 선택 → 시작**
```
GET /api/levels → 레벨 선택 → GET /api/session?lv → /ws/game 연결 (현재 상태 스냅샷 받음)
→ Enter: {t:"start", lv} → Game.start() 확인: 진행 중? 처리 중? 두 로봇 start_ready? 레벨 파일 변경?
→ game_manager에 START 요청 (2초 제한) → 수락되면 이 화면이 조작권
→ GameState(RUN) 도착 → {t:"st", s:"run"} 모든 화면에 방송
```

**② WASD 조작**
```
키 → 비트마스크 {t:"k", b} (+ 누르는 동안 100 ms마다 하트비트 {t:"h"})
→ ws_game: 조작권·일시정지 확인 → Teleop: 바뀌면 즉시, 누르는 동안 10 Hz 발행, 0.5초 끊기면 정지
→ /tob/pumpkin/cmd_request → pumpkin_controller → velocity_gate → 펌킨 cmd_vel
```

**③ 로봇 상태 변경 → 화면 갱신**
```
ROS 콜백(별도 스레드): GameState·BooState·TF·start_ready를 받아 값만 바꿔 둠
→ Game.run() 10 Hz: 이전 값과 비교해 바뀐 것만 방송 (st·cd·tz·hit·hud·gt·sr·interactions)
→ 위치는 화면마다 5 Hz {t:"p"}, 영상은 /ws/video로 최신 1장씩
```

**④ 리플레이 기록 → 재생**
```
ReplayLog(0.1초): Game 상태·두 로봇 위치(나이 포함)를 읽기만 함 → ReplayRecorder가 길·의심 게이지·사건을 쌓음
→ clear면 data/replays/{round_id}.json을 원자적으로 확정 / over·리셋이면 버림
→ GET /api/leaderboard?lv&replay=1 (줄마다 ready·none·missing·legacy, 파일은 열지 않고 존재만 확인) → GET /api/replays/{record_id}
→ 프론트: 리더보드 "보기" → 재생 화면 (파일 형식은 `replay_recorder.py` 머리 주석, 전체 설명은 [docs/replay/README.md](../docs/replay/README.md))
```

## 3. 설계 결정

| 결정 | 이유 |
| --- | --- |
| Bridge 인터페이스로 mock·ROS를 감쌈 | 로봇 없이 개발·테스트 |
| 판정은 `game_manager` 한 곳에서만 | 서버는 옮기기만, 브라우저는 그리기만 → 결과 조작 불가 |
| 규칙은 ROS 쪽 원본 하나 (`levels.py`가 직접 불러 씀) | mock과 ROS가 같은 규칙 |
| 레벨 설정을 서버 시작 때 고정 | 파일이 바뀌면 다음 시작을 거절 → 진행 중 규칙 변경 없음 |
| 바뀐 값만 방송, 접속 시 전체 스냅샷 | 트래픽 감소, 새로고침해도 같은 상태 |
| 메시지마다 `lv`·`round` 표시 | 이전 회차·다른 레벨 정보가 섞이지 않음 |
| 시간은 서버 기준, 화면은 `t0`로 계산 | 0.5초 넘게 어긋날 때만 다시 보냄 |
| 두 로봇 `start_ready`가 참일 때만 시작 | 복귀·언도킹 전에 시작하지 않음 |
| 조작권은 연결 하나, 나머지는 관전 | 여러 탭이 동시에 조작하지 않음 |
| watchdog 0.5초 정지 | 브라우저가 멈춰도 로봇이 계속 가지 않음 |
| 이동은 controller·velocity_gate를 거침 | 게임 상태 확인과 속도 상한을 이중으로 |
| 영상은 JPEG 그대로 + 포즈 헤더, 화면마다 최신 1장 | CPU 절약, 지연이 쌓이지 않음, AR이 영상과 맞음 |
| 부우 영상은 관리자 화면이 열려 있을 때만 구독 | 로봇 Wi-Fi 송신량 절약 |
| rclpy는 별도 스레드, 게임은 asyncio | ROS 콜백이 게임 루프를 막지 않음 |
| 리플레이는 `Game`을 읽기만 하는 관찰 태스크가 남김 | `game.py`를 고치지 않고, 기록 오류가 판정·점수 저장을 막지 않음 |
| 판 하나 = 파일 하나, 한 번 만들면 바꾸지 않음 | 쓰는 도중 죽어도 반쪽 파일이 남지 않고, 기록과 파일을 판 번호 하나로 이음 |
| 위치는 나이(age)를 붙여 읽고 0.5초 넘으면 "위치 없음" | 끊긴 위치로 사건 위치를 적지 않음 (`game_manager`와 같은 기준) |
| 리플레이 시계는 진행 시간(일시정지 제외), 리더보드 시간은 카운트다운 시간 | 모래시계로 부우를 얼린 시간이 두 시계에서 다르게 흐름 |
| 리더보드 기본 응답은 그대로, 재생 상태는 `replay=1`일 때만 | 예전 화면·시험이 보는 응답 모양을 바꾸지 않음 |
| 리더보드는 파일을 열지 않고 `records`의 연결 열로 판정 | 줄이 많아도 가볍고, 옛 버전 판정은 저장 시점의 값(T1)으로 함 |
| 길·사건이 상한에 닿으면 그 판의 리플레이는 저장하지 않음 | 점수 기록은 정상 저장, 잘리거나 성긴 반쪽 리플레이를 남기지 않음 |
| 재생 데이터는 오래 캐시하고 오류 응답은 `no-store` | 파일은 바뀌지 않지만, 분실·옛 버전 오류가 복구된 뒤에도 캐시되면 안 열림 |

## 4. 단위 테스트

`pytest` **144개 모두 통과** (ROS source 상태). 대부분 mock으로 돌아가 로봇이 필요 없습니다.

| 분야 | 파일 |
| --- | --- |
| 레벨 설정·규칙 공유 | `test_shared_level`, `test_multilevel`, `test_level5_layout`, `test_art_zones`, `test_treat_zones` |
| 게임 진행·아이템 | `test_level3_interactions`, `test_level4_effects`, `test_pause`, `test_start_ready` |
| ROS 연동 | `test_game_manager_levels`, `test_level4_ros_bridge`, `test_launch_config` |
| mock·도구 | `test_mock_camera`, `test_mock_patrol`, `test_art_preview` |
| 리플레이 | `test_replay_recorder`, `test_replay_session`, `test_replay_api`, `test_bridge_pose_checked` |

```bash
source /opt/ros/jazzy/setup.bash && source ../ros2_ws/install/setup.bash
.venv/bin/python -m pytest -q
```

## 5. 폴더 구조

```
backend/
├── app/            서버 본체
│   ├── bridge/     로봇 접근 계층 (mock / ROS 2)
│   └── static/     단독 시험 화면 (/proto)
├── config/         레벨 표시 설정, 로봇 설정
├── maps/           지도 (PGM + YAML)
├── test/           pytest
└── tools/          배치 편집·점검·네트워크 측정 도구
```

## 6. 파일별 역할

| 파일 | 역할 |
| --- | --- |
| `app/main.py` | 서버 진입점. 객체 생성·정리, REST API, 프론트엔드 제공 |
| `app/settings.py` | 환경변수·경로, 로봇 설정 YAML 로드 |
| `app/levels.py` | 레벨 설정·지도 로드와 검증, `/api/session` 응답 |
| `app/game.py` | 회차 상태 기계, 판정(mock)·GameState 반영(ROS), 방송 |
| `app/ws_game.py` | `/ws/game`: 상태 스냅샷, 입력 처리, 조작권·관전 |
| `app/teleop.py` | WASD → 속도 명령, 주기 발행, watchdog |
| `app/video.py` | `/ws/video`: fps 솎기, 화면마다 최신 1장 |
| `app/protocol.py` | 영상 프레임 형식 (44바이트 헤더 + JPEG) |
| `app/admin.py` | 관리자 로그인, 회수·비상 정지·도킹 (`/ws/admin`) |
| `app/accounts.py` | 관리자 계정 (SQLite, PBKDF2) |
| `app/records.py` | 클리어 기록·리더보드 (SQLite). 판 번호(`round_id`) 열이 있으면 리플레이와 이음 |
| `app/replay_session.py` | 리플레이 기록 관찰자: `Game`을 읽기만 하고 클리어한 판을 파일로 남김 (`REPLAY_LOG=0`이면 끔) |
| `app/replay_recorder.py` | 길·의심 게이지·사건을 모으는 기록기, 파일 형식 설명, 레벨 지문 (게임·ROS와 무관한 순수 로직) |
| `app/replay_api.py` | `GET /api/replays/{record_id}`, 리더보드의 재생 상태 |
| `app/bridge/base.py` | Bridge 인터페이스 (위치의 나이를 붙이는 `*_pose_checked` 포함) |
| `app/bridge/ros_bridge.py` | 실제 ROS 2 연동 (구독·발행·서비스·액션) |
| `app/bridge/mock_bridge.py` | 가짜 로봇 (이동·영상·부우·도킹) |
| `config/level*.yaml` | 레벨별 화면 설정 (규칙은 `ros2_ws/src/tob_game/config/levels/`) |
| `config/robot*.yaml` | 로봇 토픽·속도 설정 (실물 / Gazebo) |
| `tools/` | `pick_candies` 배치 편집, `verify_level*_zones` 점검, `export_art_preview`, `net_measure` |

---

**실행:** `MOCK=1 .venv/bin/python -m uvicorn app.main:app --port 8000` (실물은 ROS를 source하고 `MOCK` 없이 실행, Gazebo는 `ROBOT_CONFIG=robot_sim.yaml`, 리플레이 파일 폴더는 `TOB_REPLAY_DIR`, 기록을 끄려면 `REPLAY_LOG=0`)

### 리플레이 연동 (T1: 기록과 리플레이 파일을 잇는 `records` 열)
리더보드의 재생 상태(`replay`·`mock`)는 `records`의 아래 열로만 판정한다(파일은 열지 않는다). `Records`가 서버를 시작할 때 옛 DB에 이 열을 덧붙인다(기존 기록은 그대로).

| 열 | 값 | 비어 있으면 |
|---|---|---|
| `round_id` | 판 번호(uuid). 리플레이 파일 이름 `{round_id}.json`. 같은 판은 한 번만 저장(유일 인덱스) | 그 줄은 "리플레이 없음"(`none`) |
| `replay_fmt` | 리플레이 형식 버전 (`replay_recorder.FMT`) | 형식을 비교하지 않음 |
| `replay_level_fp` | 저장 시점의 레벨 지문 (파일 `meta.level_fp`와 같은 값) | 레벨 변경을 비교하지 않음 |
| `replay_mock` | 시험(mock) 기록이면 1 | 시험 표시를 못 함(`mock: null`) |

- **남기는 때:** `POST /api/records`(닉네임 저장). `ReplayLog.saved`가 기억한 `{fmt, level_fp, mock}`를 `Records.add(..., round_id, replay)`로 같이 저장한다. 리플레이가 저장된 판의 기록에만 남는다.
- 같은 판을 두 번 저장하면 409다. 형식·지문이 현재와 다르면 `legacy`, 파일이 없으면 `missing`이다.
- 값이 비어 있는 기록은 `GET /api/replays/{id}`가 열 때 파일의 `meta`로 한 번 더 확인해 옛 버전이면 409를 준다.
