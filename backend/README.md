# Trick or Bot — 게임 서버 (backend)

브라우저(React 화면)와 로봇(ROS 2) 사이에서 **게임 한 판을 진행하고 그 결과를 화면에 알려 주는 서버**입니다.
FastAPI로 만들었고, 로봇이 없어도 개발할 수 있도록 가짜 로봇(mock)을 함께 제공합니다.

실행 방법 전체와 ROS 쪽 구성은 저장소 루트의 [README.md](../README.md)를 참고하세요. 이 문서는 `backend/` 디렉터리 안의 구조와 각 파일의 기능을 설명합니다.

```bash
cd backend
# 로봇 없이 (mock)
MOCK=1 .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 실제 ROS 2 로봇 / 시뮬레이터: ROS를 source한 터미널에서 MOCK 없이 실행한다.
# (venv는 --system-site-packages로 만들어야 ROS의 rclpy를 쓸 수 있다)
source /opt/ros/jazzy/setup.bash && source ../ros2_ws/install/setup.bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
ROBOT_CONFIG=robot_sim.yaml .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000   # Gazebo

# 테스트 (ROS가 필요한 테스트는 ROS가 없으면 자동으로 건너뜀)
.venv/bin/python -m pytest
```

## 한눈에 보는 동작

```
브라우저(React)  ──REST / WebSocket──▶  FastAPI (app/main.py)
                                          │
                              ┌───────────┴────────────┐
                              ▼                        ▼
                       Game (app/game.py)        VideoHub / Teleop / Admin
                       한 판의 상태·HUD·방송         영상·조작·관리자 제어
                              │
                              ▼  Bridge 인터페이스 (app/bridge/base.py)
                  ┌───────────┴────────────┐
                  ▼                        ▼
          MockBridge (가짜 로봇)      RosBridge (실제 ROS 2)
```

- **게임 판정은 서버(또는 ROS)만 합니다.** 브라우저는 키 입력을 보내고 서버가 알려 주는 값을 그리기만 합니다. 아이템 사용도 브라우저가 `use` 요청을 보내면 서버가 판정합니다.
- **두 가지 모드**
  - **mock 모드** (`MOCK=1`): 서버의 `Game`이 사탕·트릿존·아이템·제한시간을 직접 판정하고, `MockBridge`가 가짜 펌킨·부우·카메라 영상을 만듭니다.
  - **ROS 모드**: 판정은 ROS의 `game_manager`가 하고(`Bridge.remote_game = True`), 서버는 `GameState` 메시지를 화면용 메시지로 옮기고 시작·일시정지·재개·초기화·아이템 사용 같은 명령만 `GameCommand` 서비스로 보냅니다.
- **게임 규칙은 이 디렉터리에 두지 않습니다.** 사탕·트릿존·아이템 배치와 효과 시간은 `ros2_ws/src/tob_game/config/levels/*.yaml`(공통 원본)에 있고, `app/levels.py`가 그 검증 모듈과 규칙 모듈(`interactions.py`)을 그대로 불러다 씁니다. 그래서 mock과 ROS가 같은 규칙으로 움직입니다.

## 환경변수

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `MOCK` | `0` | `1`이면 ROS 없이 가짜 로봇으로 실행 |
| `ROBOT_CONFIG` | `robot.yaml` | 로봇 설정 파일(`config/` 기준). 시뮬레이터는 `robot_sim.yaml` |
| `ADMIN_ID` / `ADMIN_PASSWORD` | `admin` / `1234` | 관리자 DB가 비어 있을 때 넣는 기본 계정. 운영 환경에서는 반드시 바꿀 것 |
| `TOB_LEVEL_PATH` | (없음) | 공통 레벨 YAML을 다른 절대 경로로 바꿔 시험할 때 사용 |

실행 중 생기는 `backend/data/`(`admin.db`, `records.db`)는 git에 올리지 않습니다.

## 디렉터리 구조

| 경로 | 역할 |
| --- | --- |
| `app/` | 게임 서버 본체 (FastAPI 앱, 게임 진행, WebSocket, 관리자, DB) |
| `app/bridge/` | 로봇 접근 계층. mock 구현과 실제 ROS 2 구현이 같은 인터페이스를 따름 |
| `app/static/` | 백엔드 단독 시험용 화면 |
| `config/` | 레벨별 표시 설정, 로봇 연결 설정 |
| `maps/` | 지도(PGM 이미지 + YAML 메타데이터) |
| `test/` | pytest 테스트 |
| `tools/` | 좌표 편집·배치 점검·아트 미리보기 내보내기 도구 |
| `requirements.txt` | Python 의존성 |

### `app/` — 서버 본체

| 파일 | 기능 |
| --- | --- |
| `main.py` | 서버 진입점. 시작할 때 레벨·브리지·게임을 만들고 REST API와 WebSocket 라우터를 연결하며, 빌드된 프런트엔드(`frontend/dist`)와 시험 화면(`/proto`)을 제공 |
| `settings.py` | 환경변수와 경로 상수, 로봇 설정 YAML 로드 |
| `levels.py` | 레벨 설정 로더. 표시 설정과 ROS 공통 규칙을 합쳐 검증하고 지도(PGM)를 읽어 `/api/session` 응답을 만듦 |
| `game.py` | 게임 한 판(`Game`)의 상태 관리: 시작·일시정지·재개·종료, mock 모드의 사탕·트릿존·아이템(모래시계·망토) 판정, HUD·상호작용 메시지 방송 |
| `ws_game.py` | `/ws/game` WebSocket: 키 입력·시작·일시정지·재개·아이템 사용·하트비트 처리, 플레이/관전 구분, 조작권 이전 |
| `teleop.py` | WASD 비트마스크를 이동 명령으로 바꿔 일정 주기로 발행, 입력이 끊기면 정지 |
| `video.py` | `/ws/video`: 로봇 카메라 JPEG를 목표 fps로 솎아 클라이언트마다 최신 1장만 전송 |
| `protocol.py` | `/ws/video` 바이너리 프레임 형식(44바이트 헤더 + JPEG) |
| `admin.py` | 관리자 로그인과 로봇 제어(`/ws/admin`): 도킹·언도킹, 한 대씩 강제 회수, 비상 정지 |
| `accounts.py` | 관리자 계정 저장소(SQLite, PBKDF2 해시) |
| `records.py` | 클리어 기록 저장소(SQLite). 서버가 판정한 기록만 저장 |
| `__init__.py` | 패키지 표시 |

### `app/bridge/` — 로봇 접근 계층

게임 서버는 로봇에 대해 **이 계층을 통해서만** 알 수 있습니다. 서버 코드는 mock인지 ROS인지 구분하지 않습니다.

| 파일 | 기능 |
| --- | --- |
| `__init__.py` | `MOCK` 값에 따라 `MockBridge` 또는 `RosBridge`를 만듦 |
| `base.py` | `Bridge` 추상 인터페이스: 카메라 정보, 이동 명령, 게임 명령 요청(시작·일시정지·재개·초기화·아이템 사용), 부우 상태, 도킹, 로봇 상태 등 |
| `mock_bridge.py` | 가짜 로봇. 펌킨 이동, Pillow로 그린 1인칭 카메라 영상, 부우 순찰·의심 게이지, 가짜 배터리·도킹·충돌 감시 |
| `ros_bridge.py` | 실제 ROS 2(rclpy). 카메라·TF·부우 상태·`GameState`를 구독하고 이동 요청·`GameCommand`·도킹 액션을 보냄 |

### `app/static/`

| 파일 | 기능 |
| --- | --- |
| `index.html` | 백엔드 단독 시험 화면(`/proto`). React 앱 없이 영상·HUD·키 입력 확인. `frontend/dist`가 없으면 `/`에서도 이 화면을 보여 줌 |

### `config/` — 설정

| 파일 | 기능 |
| --- | --- |
| `level1.yaml` ~ `level5.yaml` | 레벨별 **표시 설정**: 영상 fps, 두근두근 반경, CCTV, 탈출문 그림 방향, mock 부우 순찰선, 그리고 공통 규칙 YAML과 지도 파일의 경로(이 파일의 부모 디렉터리 기준) |
| `robot.yaml` | 실물 로봇 설정: 펌킨(`/robot2`)·부우(`/robot1`)의 이동 요청·카메라·TF·도킹·배터리 토픽, 속도 한계 |
| `robot_sim.yaml` | Gazebo 시뮬레이터용. `robot.yaml`과 같은 구조에 preview 카메라 토픽과 시뮬레이션 시간 사용 |
> 이 디렉터리의 `levelN.yaml`은 화면·mock 전용 값만 담습니다. 레벨 규칙 (제한시간, 사탕·트릿존·아이템 배치, 효과 시간)은 `ros2_ws/src/tob_game/config/levels/`에 있습니다. 


### `maps/` — 지도

| 파일 | 기능 |
| --- | --- |
| `holloween_pumpkin.pgm` / `.yaml` | 펌킨(플레이어 로봇)용 지도. 게임 화면과 mock이 읽는 지도 |
| `holloween_boo.pgm` / `.yaml` | 부우(추격 로봇)용 지도. 탈출문 영역에 진입하지 못하게 만든 지도 |
| `past_map/` | 이전 버전 지도 보관용. 현재 게임은 사용하지 않음 |
| `holloween_pumpkin.png` / `holloween_boo.png` | 위 두 PGM을 PNG로 바꾼 설명용 미리보기. 내용은 같고 게임은 읽지 않음 |

| 펌킨(플레이어)용 · `holloween_pumpkin` | 부우(술래)용 · `holloween_boo` |
| :---: | :---: |
| <img src="maps/holloween_pumpkin.png" width="240" alt="펌킨용 지도: 탈출존으로 가는 통로가 열려 있음"> | <img src="maps/holloween_boo.png" width="240" alt="부우용 지도: 왼쪽 아래 탈출존으로 들어가는 좁은 통로 입구가 막혀 있음"> |
| 탈출존으로 가는 통로가 열려 있음 | 왼쪽 아래, 탈출존으로 들어가는 좁은 통로 입구가 막혀 있음 |

> 하드웨어적인 맵이 한 가지임에도 불구하고 로봇에 따라 맵이 따로 있는 이유는, 안전상의 이유로 부(술래)가 탈출존의 좁은 통로로 들어가는 것을 막기 위함입니다.

### `test/` — 테스트 (pytest)

ROS가 없는 환경에서도 대부분 실행되고, ROS가 필요한 테스트는 `importorskip`으로 건너뜁니다.

| 파일 | 기능 |
| --- | --- |
| `conftest.py` | 공용 설정. 운영 파일을 건드리지 않는 임시 레벨 설정 픽스처 |
| `test_shared_level.py` | 공통 설정·웹 API·mock·저장 도구의 회귀 |
| `test_multilevel.py` | 다섯 레벨의 지도·규칙 공유, 레벨 선택은 START에서만 |
| `test_level3_interactions.py` | 트릿존·모래시계: 규칙, mock 서버, 스냅샷, GameState 전달 |
| `test_level4_effects.py` | 모래시계·망토 효과(보관 후 사용, 독립 시계, 웹캠 차단) |
| `test_level5_layout.py` | 레벨 5의 레벨 4 상속과 배치·아이템 규칙 |
| `test_level4_ros_bridge.py` | `RosBridge`가 망토 상태·관측 신선도를 화면 메시지로 넘기는지 |
| `test_game_manager_levels.py` | ROS `game_manager`의 명령·판정(아이템·망토 사용 포함) |
| `test_pause.py` | 일시정지·재개 |
| `test_treat_zones.py` | 트릿존이 `/api/session`까지 전달되는지 |
| `test_art_zones.py` | 장식용 구역이 게임 규칙을 바꾸지 않는지 |
| `test_art_preview.py` | 아트 미리보기 내보내기가 세션 직렬화를 재사용하는지 |
| `test_mock_camera.py` | mock 카메라 래스터라이저가 경계 상자에서 멈추지 않는지 |
| `test_mock_patrol.py` | mock 부우 순찰 경로(왕복·순환) |
| `test_launch_config.py` | 시뮬레이션 launch 구성이 공통 설정과 맞는지 |

### `tools/` — 개발 도구

| 파일 | 기능 | 사용 |
| --- | --- | --- |
| `pick_candies.py` | 지도 이미지를 클릭해 사탕·펌킨 시작 위치·탈출문을 찍고 레벨 YAML에 저장(Tkinter) | `python3 backend/tools/pick_candies.py [config/level1.yaml] [--start\|--gate]` |
| `export_art_preview.py` | 실제 로더로 아트 미리보기용 세션 JSON(`frontend/.art-preview/session.json`)을 만듦. 브리지를 시작하지 않음 | `python3 backend/tools/export_art_preview.py --all-levels` |
| `verify_level2_zones.py` | 레벨 2 장식 배치를 지도와 대조하는 읽기 전용 점검, 이미지·JSON 보고서 생성 | `python3 backend/tools/verify_level2_zones.py` |
| `verify_level3_zones.py` | 레벨 3 배치를 지도와 실제 3D 모델 크기에 대조 | `python3 backend/tools/verify_level3_zones.py` |
| `verify_level4_zones.py` | 레벨 4 배치(트릿 집·웹캠·아이템) 점검 | `python3 backend/tools/verify_level4_zones.py` |
| `verify_level5_zones.py` | 레벨 5 배치를 최신 레벨 4 원본·변환된 모델에 대조 | `python3 backend/tools/verify_level5_zones.py` |

점검 도구는 모두 오프라인으로 동작하며 로봇·브리지를 시작하지 않습니다. 결과 파일은 `artifacts/` 아래에 생깁니다.

## API

### REST

| 메서드 · 경로 | 설명 |
| --- | --- |
| `GET /api/levels` | 설정이 준비된 레벨 목록(id·이름·제한시간) |
| `GET /api/session?lv=` | 게임 시작 시 한 번 받는 정적 데이터: 레벨 설정 + 지도 + 카메라 내부 파라미터 |
| `GET /api/game` | 현재 상태와, 다른 화면이 플레이 중이라 관전으로 들어가야 하는지(`watch`) |
| `POST /api/game/start?lv=` | 회차 시작(운영자용). 플레이어 화면은 WebSocket `start`를 씀 |
| `POST /api/game/reset` | 시작 전 상태로 되돌림 |
| `POST /api/records` | 방금 클리어한 회차를 닉네임과 함께 저장(서버가 판정한 시간만 기록) |
| `GET /api/leaderboard?lv=&limit=` | 레벨별 빠른 순 기록 |
| `POST /api/admin/login`, `/api/admin/logout` | 관리자 로그인·로그아웃(토큰) |
| `POST /api/debug/hud`, `/api/debug/webcam` | 개발·시험용: HUD 상태 미리보기, mock 웹캠 제보 입력 |

### WebSocket

| 경로 | 설명 |
| --- | --- |
| `/ws/game` | 플레이·관전 화면의 게임 채널. 화면→서버: `k`(WASD 비트마스크 W1·A2·S4·D8), `h`(하트비트), `start`, `pause`/`resume`, `use`(`item`: `hourglass` 또는 `cloak`), `ping`. 서버→화면: `st`(상태·시간), `hud`, `interactions`(트릿·아이템·효과), `p`(위치), `cds`/`cd`(사탕), `tzs`/`tz`(트릿존), `gt`(탈출문), `det`, `hit`, `wall`, `role`/`own`/`busy`(조작권), `err` 등 |
| `/ws/video?robot=pumpkin\|boo` | 로봇 카메라 영상. 44바이트 헤더(포즈 포함) + JPEG |
| `/ws/admin?token=` | 관리자 채널. 화면→서버: `k`, `h`, `take`/`release`(강제 회수), `dock`/`undock`, `estop`. 서버→화면: 5 Hz 로봇 상태 |

### 아이템(모래시계·망토) 처리 흐름

1. 펌킨이 아이템 반경 안에 들어가면 서버(mock) 또는 `game_manager`(ROS)가 획득을 판정해 **보관**합니다. 효과는 아직 시작하지 않습니다.
2. 화면의 1번(모래시계)·2번(망토) 키가 `{t: 'use', item: ...}`를 보냅니다.
3. `ws_game.py` → `Game.use_item(kind)`가 보유·진행 중 여부를 확인합니다. mock은 직접 효과를 시작하고, ROS 모드는 `Bridge.request_use_item(round_id, kind)`로 `GameCommand`(`USE_ITEM` 또는 `USE_CLOAK`)를 보냅니다.
4. 결과는 `interactions` 메시지(`items[].held`, `effects.*`)로 돌아와 HUD가 그립니다.
