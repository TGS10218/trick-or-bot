# system_architecture_2.drawio — 추가한 연결 설명

`docs/system_architecture_2.drawio`의 **1번(시스템 구성)·9번(전체 흐름) 페이지**에서 README·코드에는 있는데 그림에 연결되어 있지 않던 데이터 흐름을 **검정색**으로 추가했다. 이 문서는 무엇을 어디에 연결했는지 설명한다.

## 읽는 법

- **검정 선 · 검정 테두리 노드** = 이번에 추가한 것이다. 기존 선·노드는 원래 색 그대로다.
- 선 라벨은 기존 형식을 따른다: `토픽명(내용)` · 필요하면 `출발 → 도착`.
- **실선** = 통신(토픽·서비스·액션·WebSocket·HTTP)이나 파일에 쓰기. **점선** = 설정 파일·환경변수를 읽음(`파라미터 …`), 복제, 또는 문서에만 있고 아직 구현되지 않은 흐름(라벨에 "구현 전").
- **양방향 화살표** = 요청/응답을 한 줄로 합친 것이다. 라벨의 `↓`는 화살표 방향(출발 → 도착), `↑`는 반대 방향이다. (기존 1번 페이지의 `/tob/game/command` · `/tob/game/state` 선과 같은 표기)
- 노드 이름 뒤의 `id`는 draw.io에서 찾을 때 쓰는 셀 id다. 새로 만든 것은 `ad1_…`(1번)·`ad9_…`(9번), 선은 `ad1e_…`·`ad9e_…`로 시작한다.

### 수정 범위

- 수정한 페이지는 **1번과 9번뿐**이다. 2~8번, 10번, 11번은 바이트 단위로 그대로다(사용자가 직접 고친 내용 포함).
- 기존 노드·선은 건드리지 않았다. 새 노드를 넣을 자리를 만들려고 **레인(배경 상자) 크기만 3곳 키웠다**: 1번 PC3 레인 폭 300 → 460, 1번 PC2 레인 높이 408 → 498, 9번 PC2 레인 높이 940 → 1135.
- 1번 페이지에서 `robot_sound_node`를 뺀 것은 기존 편집 의도로 보고 다시 넣지 않았다. 9번에서는 소리 입력 4개를 연결했다.

합계: 새 노드 27개(레인 1개 포함) · 새 선 105개 (1번 40개 · 9번 65개)

## 1. 시스템 구성

### 새 노드

| 노드 (id) | 내용 | 근거 |
| --- | --- | --- |
| 시뮬레이터 (Gazebo) — 실제 TurtleBot 4 대신 · simulation/ (`ad1_sim_lane`) | 새 노드를 묶는 배경 상자 | `simulation/README.md` |
| `ad1_adm_ctl` | 관리자 제어 · /ws/admin · (AdminControl) | `backend/app/admin.py` |
| `ad1_adm_db` | admin.db (SQLite) · 관리자 계정 | `backend/app/accounts.py · docs/database.md §3` |
| `ad1_mapweb` | 지도 holloween_pumpkin · backend/maps (웹이 읽는 원본) | `backend/app/levels.py load_map` |
| `ad1_dist` | frontend/dist · 빌드 결과 · assets | `backend/app/main.py (FRONTEND_DIST 마운트)` |
| `ad1_rh2` | return_home_node (/robot2) · ⚙ control.yaml · level1.yaml | `ros2_ws/src/tob_control/tob_control/return_home_node.py · config/control.yaml` |
| `ad1_sim` | Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) · /robot1 부우 · /robot2 펌킨 · 각자 AMCL · use_sim_time · cmd_vel은 TwistStamped | `simulation/README.md` |
| `ad1_sdf` | holloween.sdf · (월드 · 사탕 자리 · 탈출존) | `simulation/tools/map_to_world.py` |
| `ad1_robotsim` | robot_sim.yaml · (시뮬레이터용 로봇 설정) | `backend/config/robot_sim.yaml` |

### 관리자 채널 (/ws/admin · 강제 회수 · 도킹 · 비상 정지)

관리자 화면이 `/ws/admin`으로 로봇을 한 대씩 강제 회수(키보드 조작)하고, 도킹·언도킹 버튼과 비상 정지를 보내는 흐름이다. 서버는 `cmd_vel`을 `velocity_gate`를 거치지 않고 로봇에 바로 발행한다(회수 중에는 플레이어 조작을 잠근다). 로봇의 배터리·도킹 상태는 5 Hz 상태 방송으로 관리자 화면에 간다. 로그인은 `admin.db`를 읽는다. `/robot1/admin_override`는 서버가 발행하지만 구독하는 부우 노드가 아직 없어 점선으로 그렸다.

근거: `backend/app/admin.py · backend/app/accounts.py · backend/app/bridge/ros_bridge.py(send_*_cmd · set_boo_override · dock · robot_status) · frontend/src/pages/AdminPage.jsx`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 1 | 웹 브라우저 (같은 Wi-Fi) (`p1c4`) ↔ 관리자 제어 (`adm_ctl`) | ↓ /ws/admin · /api/admin/*(제어 · 로그인) / ↑ /ws/admin(로봇 상태 5 Hz) | 통신 · 양방향 |
| 2 | 관리자 제어 (`adm_ctl`) → admin.db (SQLite) (`adm_db`) | admin.db(계정 조회) | 통신 |
| 3 | 관리자 제어 (`adm_ctl`) ↔ TurtleBot 4 · 부우 /robot1 (`p1c33`) | ↓ /robot1/cmd_vel · dock · undock(관리자 회수) / ↑ /robot1/battery_state · dock_status | 통신 · 양방향 |
| 4 | 관리자 제어 (`adm_ctl`) ↔ TurtleBot 4 · 펌킨 /robot2 (`p1c36`) | ↓ /robot2/cmd_vel · dock · undock(관리자 회수) / ↑ /robot2/battery_state · dock_status | 통신 · 양방향 |
| 5 | 관리자 제어 (`adm_ctl`) → boo_controller_node (`p1c7`) | /robot1/admin_override(구독 노드 없음 · 구현 전) | 구현 전 |

### 게임 명령 · 상태 · 기록

`GameCommand`로 PAUSE·RESUME·USE_ITEM·USE_CLOAK을 보내는 흐름과, `game_manager`가 `boo_controller`에 상태·이벤트를 보내는 흐름, 회차 결과를 `rounds.jsonl`에 기록하는 흐름이다. `/robot2/collision_monitor_state`(벽 막힘)와 `/robot1/tf`(부우 위치)는 웹 서버가 화면에 쓰는 입력이다.

근거: `backend/app/ws_game.py · backend/app/game.py(use_item · pause · resume) · ros2_ws/src/tob_game/tob_game/game_manager_node.py · tob_control/boo_controller_node.py · backend/app/bridge/ros_bridge.py`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 6 | 웹 백엔드 FastAPI :8000 (`p1c18`) → game_manager (`p1c19`) | /tob/game/command(PAUSE · RESUME · USE_ITEM · USE_CLOAK) | 통신 |
| 7 | game_manager (`p1c19`) → boo_controller_node (`p1c7`) | /tob/game/state · event(상태 · 피격 · 아이템 효과) | 통신 |
| 8 | game_manager (`p1c19`) → rounds.jsonl (`p1c24`) | rounds.jsonl(회차 결과) | 통신 |
| 9 | collision_monitor (+ lifecycle_manager) (`p1c27`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /robot2/collision_monitor_state(벽 막힘) | 통신 |
| 10 | map_server · amcl (/robot1) (`p1c10`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /robot1/tf(부우 위치 · 미니맵) | 통신 |

### 게임 종료 뒤 복귀 · 시작 준비 (return_home_node, interfaces.md §9.8)

게임이 끝나면 각 로봇의 `return_home_node`가 도크 앞으로 이동해 도킹하고, 다음 시작 전에 상대 로봇 도킹 확인 → 초기 위치 알림 → 언도킹 → AMCL 위치 검증을 거쳐 `start_ready`를 참으로 낸다(`interfaces.md` §9.8). `boo_controller`는 `/robot1/start_ready`를 받아야 움직인다. 웹 백엔드가 두 로봇의 `start_ready`를 보고 시작 버튼을 막는 부분은 문서에만 있고 코드에는 없어 점선("구현 전")으로 그렸다.

근거: `ros2_ws/src/tob_control/tob_control/return_home_node.py · start_sequence.py · docs/interfaces.md §4.1 · §9.8`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 11 | game_manager (`p1c19`) → return_home_node (선택) (`p1c6`) | /tob/game/state(회차 종료 · 복귀 요청) | 통신 |
| 12 | return_home_node (선택) (`p1c6`) → Nav2 (/robot1) (`p1c8`) | NavigateToPose(도크 앞 이동, 액션) | 통신 |
| 13 | return_home_node (선택) (`p1c6`) ↔ TurtleBot 4 · 부우 /robot1 (`p1c33`) | ↓ /robot1/dock · undock(액션) / ↑ /robot1/dock_status · odom | 통신 · 양방향 |
| 14 | return_home_node (선택) (`p1c6`) ↔ map_server · amcl (/robot1) (`p1c10`) | ↓ /robot1/initialpose(시작 위치) / ↑ amcl_pose(위치 확인) | 통신 · 양방향 |
| 15 | return_home_node (선택) (`p1c6`) → boo_controller_node (`p1c7`) | /robot1/start_ready(Bool · 시작 준비) | 통신 |
| 16 | TurtleBot 4 · 펌킨 /robot2 (`p1c36`) → return_home_node (선택) (`p1c6`) | /robot2/dock_status(상대 도킹 확인) | 통신 |
| 17 | return_home_node (선택) (`p1c6`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /robot1/start_ready · 웹 구독 구현 전 | 구현 전 |
| 18 | game_manager (`p1c19`) → return_home_node (/robot2) (`rh2`) | /tob/game/state(회차 종료 · 복귀 요청) | 통신 |
| 19 | return_home_node (/robot2) (`rh2`) ↔ map_server · amcl (/robot2) (`p1c29`) | ↓ /robot2/initialpose(시작 위치) / ↑ amcl_pose(위치 확인) | 통신 · 양방향 |
| 20 | return_home_node (/robot2) (`rh2`) ↔ TurtleBot 4 · 펌킨 /robot2 (`p1c36`) | ↓ /robot2/dock · undock · cmd_vel(탈출존 빠져나오기) / ↑ /robot2/dock_status · odom | 통신 · 양방향 |
| 21 | TurtleBot 4 · 부우 /robot1 (`p1c33`) → return_home_node (/robot2) (`rh2`) | /robot1/dock_status(상대 도킹 확인) | 통신 |
| 22 | return_home_node (/robot2) (`rh2`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /robot2/start_ready · 웹 구독 구현 전 | 구현 전 |

### 설정 파일 · 지도 · 정적 파일 읽기

공통 레벨 YAML(`level1.yaml`)을 읽는 곳(웹 서버·`boo_controller` 잡힘 규칙·`return_home_node` 시작/도크 좌표), 웹이 읽는 지도(`backend/maps`)와 그 복제본(`tob_bringup/maps`), 빌드된 프런트엔드 정적 파일, 개발 서버 프록시, 시뮬레이터용 `robot_sim.yaml` 선택을 연결했다.

근거: `backend/app/levels.py · backend/app/settings.py · ros2_ws/src/tob_game/tob_game/level_loader.py · tob_control/capture_monitor.py · return_home_node.py · tob_bringup/maps/README.md · backend/app/main.py · frontend/vite.config.js`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 23 | level1.yaml (`p1c21`) → return_home_node (선택) (`p1c6`) | 파라미터 start_poses(시작 · 도크 앞 좌표) | 설정·파일 읽기 |
| 24 | level1.yaml (`p1c21`) → return_home_node (/robot2) (`rh2`) | 파라미터 start_poses · exit_zone | 설정·파일 읽기 |
| 25 | level1.yaml (`p1c21`) → boo_controller_node (`p1c7`) | 파라미터 rules.capture(잡힘 거리 · 유지 시간) | 설정·파일 읽기 |
| 26 | level1.yaml (`p1c21`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | 파라미터 level_config_path(공통 레벨) | 설정·파일 읽기 |
| 27 | 지도 holloween_pumpkin (`mapweb`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | 파라미터 map_yaml(지도 점유 격자) | 설정·파일 읽기 |
| 28 | 지도 holloween_pumpkin (`mapweb`) → 지도 holloween_pumpkin (`p1c30`) | 복제본(원본은 backend/maps) | 설정·파일 읽기 |
| 29 | frontend/dist (`dist`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | 정적 파일 서빙(npm run build) | 설정·파일 읽기 |
| 30 | 웹 브라우저 (같은 Wi-Fi) (`p1c4`) → 프론트엔드 (`p1c23`) | http :5173(개발 서버) | 통신 |
| 31 | 프론트엔드 (`p1c23`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /api · /ws 프록시(→ :8000) | 통신 |
| 32 | robot_sim.yaml (`robotsim`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | 파라미터 ROBOT_CONFIG=robot_sim.yaml | 설정·파일 읽기 |

### 시뮬레이터 (Gazebo)

`simulation/README.md` 기준이다. 월드(`holloween.sdf`)는 `map_to_world.py`가 지도와 레벨 YAML로 만들고, Gazebo는 실제 TurtleBot 4 대신 `/robotN`의 센서 토픽을 내보내며 `cmd_vel`(TwistStamped)을 받는다. 카메라는 preview 토픽을 compressed로 변환해 웹 서버가 받는다.

근거: `simulation/README.md · simulation/tools/map_to_world.py · simulation/launch/pumpkin_run_sim.launch.py · backend/config/robot_sim.yaml`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 33 | level1.yaml (`p1c21`) → holloween.sdf (`sdf`) | map_to_world.py(시작 · 사탕 · 탈출존) | 설정·파일 읽기 |
| 34 | 지도 holloween_pumpkin (`mapweb`) → holloween.sdf (`sdf`) | map_to_world.py(지도 벽) | 설정·파일 읽기 |
| 35 | holloween.sdf (`sdf`) → Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) | 파라미터 world(holloween.sdf) | 설정·파일 읽기 |
| 36 | Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) → map_server · amcl (/robot1) (`p1c10`) | /robot1/scan · odom · TF · preview(시뮬 센서) | 통신 |
| 37 | Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) → map_server · amcl (/robot2) (`p1c29`) | /robot2/scan · odom · TF(시뮬 센서) | 통신 |
| 38 | Nav2 (/robot1) (`p1c8`) → Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) | /robot1/cmd_vel(시뮬 구동) | 통신 |
| 39 | collision_monitor (+ lifecycle_manager) (`p1c27`) → Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) | /robot2/cmd_vel(시뮬 구동) | 통신 |
| 40 | Gazebo 시뮬레이터 (pumpkin_run_sim.launch.py) (`sim`) → 웹 백엔드 FastAPI :8000 (`p1c18`) | /robot2/oakd/rgb/preview/image_raw/compressed(시뮬 카메라) | 통신 |

## 9. 전체 흐름 (2~8 통합)

### 새 노드

| 노드 (id) | 내용 | 근거 |
| --- | --- | --- |
| `ad9_adm_ui` | 관리자 화면 (로그인 후) · 강제 회수 · 도킹 · 언도킹 · 비상 정지 · 로봇 상태 · 부우 카메라 | `frontend/src/pages/AdminPage.jsx` |
| `ad9_adm_ctl` | 관리자 제어 /ws/admin (AdminControl) · take · release · dock · undock · estop · 회수는 한 번에 한 대 · 회수 · 비상 정지 중 · 플레이어 조작 잠금 · 상태 5 Hz 방송 | `backend/app/admin.py` |
| `ad9_mapweb` | holloween_pumpkin · .yaml · .pgm (backend/maps) · 웹이 읽는 지도 원본 | `backend/app/levels.py load_map · backend/maps/` |
| `ad9_assets` | frontend/dist · public/assets · GLB 모델 3개 · mp3 59개 · bgm/loops.json | `backend/app/main.py · frontend/public/assets` |
| `ad9_adm_db` | admin.db (SQLite) · backend/data/ · 관리자 계정 | `backend/app/accounts.py · docs/database.md §3` |
| `ad9_env` | 환경변수 (서버를 켤 때) · ROBOT_CONFIG : robot.yaml(기본) · robot_sim.yaml · ADMIN_ID · ADMIN_PASSWORD : 기본 관리자 계정 · TOB_LEVEL_PATH : 공통 레벨 YAML 경로 (없으면 level1.yaml) | `backend/app/settings.py · backend/app/levels.py · ros2_ws/src/tob_bringup/launch/*.launch.py` |
| `ad9_robotsim` | robot_sim.yaml (웹 백엔드) · 시뮬레이터용 토픽 이름 | `backend/config/robot_sim.yaml` |
| `ad9_pts` | webcam_map_points.yaml (tools/) · 웹캠 픽셀 ↔ 지도 좌표 짝 | `tools/webcam_map_points.yaml` |
| `ad9_calib` | calibrate_webcam.py (tools/) · 호모그래피 계산 → · camera_mapping.yaml 형식으로 저장 | `tools/calibrate_webcam.py` |
| `ad9_pick` | pick_candies.py (backend/tools/) · 지도를 클릭해 사탕 · 시작 위치 · · 탈출문 좌표를 레벨 YAML에 저장 | `backend/tools/pick_candies.py` |
| `ad9_pause` | PAUSE · RESUME 수신 · (/tob/game/command) | `ros2_ws/src/tob_game/tob_game/game_manager_node.py _command` |
| `ad9_item` | 아이템 보관 · 사용 (interactions.py) · 펌킨이 반경 0.3 m 안에 들어가면 획득 → 보관(held_items) · USE_ITEM : 모래시계 10 s — 타이머 · 부우 정지 · USE_CLOAK : 망토 5 s — 부우 관측 사용 차단 · 두 효과 시계는 서로 독립 · 일시정지 중엔 멈춤 | `ros2_ws/src/tob_game/tob_game/interactions.py · config/levels/level*.yaml(items)` |
| `ad9_boo_fx` | 아이템 효과 반영 · boo_frozen : 이동 액션 취소 · · FSM 시간 동결 · pumpkin_cloaked : 직접 · 웹캠 관측 무시 · (만료 뒤 새 관측만 사용) | `ros2_ws/src/tob_control/tob_control/boo_controller_node.py _set_hourglass · _set_cloak` |
| `ad9_rh1` | return_home_node · (/robot1) · 도킹 확인 → 초기 위치 → · 언도킹 → 위치 검증 → · start_ready · 복귀 · 도킹 | `ros2_ws/src/tob_control/tob_control/return_home_node.py · start_sequence.py` |
| `ad9_wd1` | nav2_watchdog (/robot1) · Nav2가 active가 될 때까지 · 최대 5번 다시 시작 | `ros2_ws/src/tob_control/tob_control/nav2_watchdog.py · navigation.launch.py` |
| `ad9_wd2` | nav2_watchdog (/robot2) · 펌킨 복귀 Nav2가 active가 될 때까지 다시 시작 | `ros2_ws/src/tob_control/tob_control/nav2_watchdog.py · pumpkin_nav2.launch.py` |
| `ad9_nav2yaml` | nav2_pumpkin.yaml (tob_control/config) · 펌킨 복귀용 Nav2 파라미터 (경량) | `ros2_ws/src/tob_bringup/launch/pumpkin_nav2.launch.py` |
| `ad9_op` | 운영자 (터미널 ros2 service call) · 복귀 요청 · 준비 실패 뒤 재확인 · 준비 상태 확인 | `docs/interfaces.md §4.1 · §9.8` |

### 관리자 채널 (로그인 · /ws/admin · 강제 회수 · 도킹 · 비상 정지)

관리자 화면이 `/ws/admin`으로 로봇을 한 대씩 강제 회수(키보드 조작)하고, 도킹·언도킹 버튼과 비상 정지를 보내는 흐름이다. 서버는 `cmd_vel`을 `velocity_gate`를 거치지 않고 로봇에 바로 발행한다(회수 중에는 플레이어 조작을 잠근다). 로봇의 배터리·도킹 상태는 5 Hz 상태 방송으로 관리자 화면에 간다. 로그인은 `admin.db`를 읽는다. `/robot1/admin_override`는 서버가 발행하지만 구독하는 부우 노드가 아직 없어 점선으로 그렸다.

근거: `backend/app/admin.py · accounts.py · bridge/ros_bridge.py(send_pumpkin_admin_cmd · send_boo_cmd · set_boo_override · dock · robot_status) · frontend/src/pages/AdminPage.jsx`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 1 | 관리자 화면 (로그인 후) (`adm_ui`) ↔ 관리자 제어 /ws/admin (AdminControl) (`adm_ctl`) | ↓ /ws/admin(제어 · 로그인 /api/admin/*) · 브라우저 → PC3 / ↑ /ws/admin(로봇 상태 5 Hz) · PC3 → 브라우저 | 통신 · 양방향 |
| 2 | 관리자 제어 /ws/admin (AdminControl) (`adm_ctl`) → admin.db (SQLite) (`adm_db`) | admin.db(계정 조회 · PBKDF2 해시 확인) | 통신 |
| 3 | 관리자 제어 /ws/admin (AdminControl) (`adm_ctl`) → 웹 ROS 브리지 (`p8c14`) | 내부 호출(send_pumpkin_admin_cmd · send_boo_cmd · dock · set_boo_override) | 통신 |
| 4 | 관리자 제어 /ws/admin (AdminControl) (`adm_ctl`) → 웹 백엔드 /ws/game (`p8c10`) | 내부 호출(플레이어 조작 잠금 · 회수 · 비상 정지 중 locked) | 통신 |
| 5 | 웹 ROS 브리지 (`p8c14`) → motion_control (Create 3) (`p8c29`) | /robot2/cmd_vel(관리자 강제 회수 · 비상 정지 0 속도) · PC3 → TB4 펌킨 | 통신 |
| 6 | 웹 ROS 브리지 (`p8c14`) → motion_control (Create 3) (`p8c29`) | /robot2/dock · undock(Dock · Undock 액션 · 관리자 버튼) · PC3 → TB4 펌킨 | 통신 |
| 7 | 웹 ROS 브리지 (`p8c14`) → motion_control (Create 3) (`p7c22`) | /robot1/cmd_vel(관리자 강제 회수 · 비상 정지 0 속도) · PC3 → TB4 부우 | 통신 |
| 8 | 웹 ROS 브리지 (`p8c14`) → motion_control (Create 3) (`p7c22`) | /robot1/dock · undock(Dock · Undock 액션 · 관리자 버튼) · PC3 → TB4 부우 | 통신 |
| 9 | 웹 ROS 브리지 (`p8c14`) → boo_controller_node (BooFsm, 10 Hz) (`p2c3`) | /robot1/admin_override(Bool · 부우 자율 이동 정지) · 구독 노드 없음 · 구현 전 | 구현 전 |
| 10 | robot_state 등 상태 노드 (Create 3) (`t2_state`) → 웹 ROS 브리지 (`p8c14`) | /robot2/battery_state · dock_status(배터리 · 도킹 상태 → 관리자 화면) · TB4 펌킨 → PC3 | 통신 |
| 11 | robot_state 등 상태 노드 (Create 3) (`t1_state`) → 웹 ROS 브리지 (`p8c14`) | /robot1/battery_state · dock_status(배터리 · 도킹 상태 → 관리자 화면) · TB4 부우 → PC3 | 통신 |
| 12 | AMCL (`p2c20`) → 웹 ROS 브리지 (`p8c14`) | /robot1/tf(map→base_link 부우 위치 · 미니맵) · PC1 → PC3 | 통신 |
| 13 | 환경변수 (서버를 켤 때) (`env`) → admin.db (SQLite) (`adm_db`) | ADMIN_ID · ADMIN_PASSWORD(관리자 DB가 비었을 때 넣는 기본 계정) | 설정·파일 읽기 |

### 일시정지 · 재개 · 아이템 사용

브라우저의 ESC(일시정지·재개)와 1·2 키(아이템 사용)가 `/ws/game` → 웹 ROS 브리지 → `/tob/game/command`(PAUSE·RESUME·USE_ITEM·USE_CLOAK) → `game_manager`로 가는 흐름이다. 획득한 아이템은 보관되고, 사용하면 `GameState`(`held_item_ids`·`boo_frozen`·`pumpkin_cloaked`…)가 웹 HUD(아이템 칸)와 `boo_controller`로 간다. 모래시계는 부우 이동과 타이머를 멈추고, 망토는 부우의 직접·웹캠 관측을 무시하게 한다.

근거: `backend/app/ws_game.py(t=pause·resume·use) · backend/app/game.py · backend/app/bridge/ros_bridge.py(request_pause·resume·use_item) · ros2_ws/src/tob_game/tob_game/game_manager_node.py · interactions.py · docs/interfaces.md §9.3~9.4`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 14 | 키 입력 WASD (`p8c8`) → 웹 백엔드 /ws/game (`p8c10`) | /ws/game({t:pause|resume} · ESC 일시정지 · 재개) | 통신 |
| 15 | 키 입력 WASD (`p8c8`) → 웹 백엔드 /ws/game (`p8c10`) | /ws/game({t:use, item:hourglass|cloak} · 1 · 2 키 아이템 사용) | 통신 |
| 16 | 웹 ROS 브리지 (`p8c14`) → PAUSE · RESUME 수신 (`pause`) | /tob/game/command(PAUSE · RESUME 요청, srv) · PC3 → PC4 | 통신 |
| 17 | PAUSE · RESUME 수신 (`pause`) → RUNNING · 타이머 시작 (`p5c22`) | 상태 전환(PAUSED ↔ RUNNING · 타이머 · 판정 일시정지 · 재개 때 새 관측만 사용) | 통신 |
| 18 | 웹 ROS 브리지 (`p8c14`) → 아이템 보관 · 사용 (interactions.py) (`item`) | /tob/game/command(USE_ITEM · USE_CLOAK 요청, srv) · PC3 → PC4 | 통신 |
| 19 | robot_pose_node (`p3c19`) → 아이템 보관 · 사용 (interactions.py) (`item`) | /tob/pumpkin/pose(아이템 획득 판정 · 반경 0.3 m) · PC2 → PC4 | 통신 |
| 20 | 아이템 보관 · 사용 (interactions.py) (`item`) → /tob/game/state 발행 → (`p5c30`) | GameState(held_item_ids · boo_frozen · pumpkin_cloaked · *_remaining_s) | 통신 |
| 21 | 웹 ROS 브리지 (`p8c14`) → 화면 갱신 (`p8c9`) | /ws/game({t:interactions} 아이템 보유 · 모래시계 · 망토 효과 → HUD 아이템 칸 1 · 2) | 통신 |
| 22 | /tob/game/state 발행 → (`p5c30`) → 아이템 효과 반영 (`boo_fx`) | /tob/game/state(boo_frozen · pumpkin_cloaked) · PC4 → PC1 | 통신 |
| 23 | 아이템 효과 반영 (`boo_fx`) → 순찰 지점 · 펌킨 위치를 (`p2c16`) | 모래시계 중 이동 목표 취소 · 동결(boo_frozen) | 통신 |
| 24 | 아이템 효과 반영 (`boo_fx`) → 펌킨이 보이나? (`p2c7`) | 망토 중 관측 무시 · 만료 뒤 새 관측만 사용(pumpkin_cloaked) | 통신 |

### 게임 종료 뒤 복귀 · 시작 준비 (/robot1 · /robot2 return_home_node)

게임이 끝나면 각 로봇의 `return_home_node`가 도크 앞으로 이동해 도킹하고, 다음 시작 전에 상대 로봇 도킹 확인 → 초기 위치 알림 → 언도킹 → AMCL 위치 검증을 거쳐 `start_ready`를 참으로 낸다(`interfaces.md` §9.8). `boo_controller`는 `/robot1/start_ready`를 받아야 움직인다. 웹 백엔드가 두 로봇의 `start_ready`를 보고 시작 버튼을 막는 부분은 문서에만 있고 코드에는 없어 점선("구현 전")으로 그렸다.

근거: `ros2_ws/src/tob_control/tob_control/return_home_node.py · start_sequence.py · config/control.yaml(/robot1·/robot2/return_home) · docs/interfaces.md §4.1 · §9.8`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 25 | /tob/game/state 발행 → (`p5c30`) → return_home_node (`rh1`) | /tob/game/state(회차 종료 감지 · 복귀 요청) · PC4 → PC1 | 통신 |
| 26 | return_home_node (`rh1`) → bt_navigator (`p7c7`) | NavigateToPose(도크 앞 이동 목표, 액션) | 통신 |
| 27 | return_home_node (`rh1`) → motion_control (Create 3) (`p7c22`) | /robot1/dock · undock(Dock · Undock 액션) · PC1 → TB4 부우 | 통신 |
| 28 | robot_state 등 상태 노드 (Create 3) (`t1_state`) → return_home_node (`rh1`) | /robot1/dock_status · odom(도킹 상태 · 이동 확인) · TB4 부우 → PC1 | 통신 |
| 29 | return_home_node (`rh1`) ↔ AMCL (`p2c20`) | ↓ /robot1/initialpose(도크 자리 · 시작 위치 알림, TRANSIENT_LOCAL) / ↑ amcl_pose(AMCL 위치 확인) | 통신 · 양방향 |
| 30 | return_home_node (`rh1`) → 게임 RUNNING (`p2c5`) | /robot1/start_ready(Bool · 시작 준비 완료) · return_home → boo_controller | 통신 |
| 31 | robot_state 등 상태 노드 (Create 3) (`t2_state`) → return_home_node (`rh1`) | /robot2/dock_status(상대 로봇 도킹 확인 · peer_dock_status_topic) · TB4 펌킨 → PC1 | 통신 |
| 32 | control.yaml (boo_controller) (`p2c44`) → return_home_node (`rh1`) | 파라미터 /robot1/return_home(dock_pose_xy_yaw · peer_dock_status_topic · 재시도 횟수) | 설정·파일 읽기 |
| 33 | level1.yaml (공통 레벨) (`p2c46`) → return_home_node (`rh1`) | 파라미터 layout.start_poses(시작 위치 · 도크 앞 좌표) | 설정·파일 읽기 |
| 34 | return_home_node (`rh1`) → 웹 ROS 브리지 (`p8c14`) | /robot1/start_ready(시작 버튼 허용 판단) · 웹 구독 구현 전 | 구현 전 |
| 35 | /tob/game/state 발행 → (`p5c30`) → return_home_node (/robot2) (`x_rh2`) | /tob/game/state(회차 종료 감지 · 복귀 요청) · PC4 → PC2 | 통신 |
| 36 | return_home_node (/robot2) (`x_rh2`) ↔ AMCL (`p3c18`) | ↓ /robot2/initialpose(시작 위치 알림, TRANSIENT_LOCAL) / ↑ amcl_pose(AMCL 위치 확인) | 통신 · 양방향 |
| 37 | return_home_node (/robot2) (`x_rh2`) → motion_control (Create 3) (`p8c29`) | /robot2/undock(Undock 액션) · PC2 → TB4 펌킨 | 통신 |
| 38 | return_home_node (/robot2) (`x_rh2`) → motion_control (Create 3) (`p8c29`) | /robot2/cmd_vel(탈출존에서 +y 0.5 m 직접 이동 · exit_move_enabled) · PC2 → TB4 펌킨 | 통신 |
| 39 | robot_state 등 상태 노드 (Create 3) (`t2_state`) → return_home_node (/robot2) (`x_rh2`) | /robot2/dock_status · odom(도킹 상태 · 이동 확인) · TB4 펌킨 → PC2 | 통신 |
| 40 | robot_state 등 상태 노드 (Create 3) (`t1_state`) → return_home_node (/robot2) (`x_rh2`) | /robot1/dock_status(상대 로봇 도킹 확인) · TB4 부우 → PC2 | 통신 |
| 41 | control.yaml (pumpkin_controller) (`p5c60`) → return_home_node (/robot2) (`x_rh2`) | 파라미터 /robot2/return_home(control.yaml · exit_move · peer_dock_status_topic) | 설정·파일 읽기 |
| 42 | level1.yaml (공통 레벨) (`p5c19`) → return_home_node (/robot2) (`x_rh2`) | 파라미터 layout.start_poses · exit_zone(시작 위치 · 도크 앞 · 탈출존) | 설정·파일 읽기 |
| 43 | return_home_node (/robot2) (`x_rh2`) → 웹 ROS 브리지 (`p8c14`) | /robot2/start_ready(시작 버튼 허용 판단) · 웹 구독 구현 전 | 구현 전 |
| 44 | 운영자 (터미널 ros2 service call) (`op`) ↔ return_home_node (/robot2) (`x_rh2`) | ↓ /robot2/return_home · start_override(Trigger 서비스 · 복귀 · 재확인) / ↑ /robot2/return_home/status(복귀 · 준비 상태) | 통신 · 양방향 |
| 45 | 운영자 (터미널 ros2 service call) (`op`) ↔ return_home_node (`rh1`) | ↓ /robot1/return_home · start_override(Trigger 서비스 · 복귀 · 재확인) / ↑ /robot1/return_home/status(복귀 · 준비 상태) | 통신 · 양방향 |

### Nav2 감시 (nav2_watchdog) · 펌킨 Nav2 설정

`nav2_watchdog`이 Nav2 lifecycle manager(`is_active` 조회, 실패 시 `manage_nodes`로 RESET → STARTUP)를 감시한다. 부우용은 `navigation.launch`, 펌킨용은 `pumpkin_nav2.launch`가 켠다. 펌킨 복귀 Nav2는 `nav2_pumpkin.yaml`을 읽는다.

근거: `ros2_ws/src/tob_control/tob_control/nav2_watchdog.py · tob_bringup/launch/navigation.launch.py · pumpkin_nav2.launch.py · tob_control/config/nav2_pumpkin.yaml`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 46 | nav2_watchdog (/robot1) (`wd1`) ↔ 함께 켜지는 서버 (Jazzy Nav2 · nav2.yaml) (`x_nv_more`) | ↓ manage_nodes(RESET → STARTUP 재시작, srv) / ↑ is_active(Trigger 조회, srv) | 통신 · 양방향 |
| 47 | nav2_watchdog (/robot2) (`wd2`) ↔ 펌킨 복귀 Nav2 (pumpkin_nav2.launch.py) (`x_pn`) | ↓ manage_nodes(RESET → STARTUP 재시작, srv) / ↑ is_active(Trigger 조회, srv) | 통신 · 양방향 |
| 48 | nav2_pumpkin.yaml (tob_control/config) (`nav2yaml`) → 펌킨 복귀 Nav2 (pumpkin_nav2.launch.py) (`x_pn`) | 파라미터 params_file(nav2_pumpkin.yaml · RewrittenYaml root_key=robot2) | 설정·파일 읽기 |

### 로봇 소리 입력 (robot_sound_node가 실제로 구독하는 토픽)

`robot_sound_node`가 실제로 구독하는 6개 토픽 중 이미 선이 있던 `/tob/game/state`·`event`를 뺀 4개(부우 상태, 두 로봇 위치, 벽 막힘)를 연결했다. 두 로봇 위치는 거리로 "두근두근" 삐 소리를 내는 데 쓴다.

근거: `ros2_ws/src/tob_sound/tob_sound/robot_sound_node.py (구독 6개: GameState · GameEvent · BooState · boo/pumpkin pose · collision_monitor_state)`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 49 | BooState 발행 /tob/boo/state (`p2c17`) → robot_sound_node (tob_sound · game.launch로 같이… (`p9s7`) | /tob/boo/state(부우 상태 → 의심 · 추격 삐 소리) · PC1 → PC4 | 통신 |
| 50 | robot_pose_node (`p2c21`) → robot_sound_node (tob_sound · game.launch로 같이… (`p9s7`) | /tob/boo/pose(부우 위치 → 두 로봇 거리 · 두근두근) · PC1 → PC4 | 통신 |
| 51 | robot_pose_node (`p3c19`) → robot_sound_node (tob_sound · game.launch로 같이… (`p9s7`) | /tob/pumpkin/pose(펌킨 위치 → 두 로봇 거리 · 두근두근) · PC2 → PC4 | 통신 |
| 52 | collision_monitor_state → (`p3c15`) → robot_sound_node (tob_sound · game.launch로 같이… (`p9s7`) | /robot2/collision_monitor_state(벽 막힘 → 삐 소리) · PC2 → PC4 | 통신 |

### 설정 파일 · 지도 · 정적 파일 · 개발 도구가 읽고 쓰는 파일

웹이 읽는 지도·정적 파일(GLB·mp3), 공통 레벨 YAML과 환경변수(`ROBOT_CONFIG`·`ADMIN_ID`·`ADMIN_PASSWORD`·`TOB_LEVEL_PATH`), 시뮬레이터 설정, 그리고 개발 도구(`calibrate_webcam.py`가 `camera_mapping.yaml`을 만들고, `pick_candies.py`가 레벨 YAML에 좌표를 저장)를 연결했다.

근거: `backend/app/settings.py · levels.py · main.py · ros2_ws/src/tob_game/tob_game/level_loader.py · tools/calibrate_webcam.py · backend/tools/pick_candies.py · tob_bringup/maps/README.md`

| # | 출발 → 도착 | 그림에 쓴 라벨 | 종류 |
| --- | --- | --- | --- |
| 53 | holloween_pumpkin (`mapweb`) → 화면 갱신 (`p8c9`) | 파라미터 map_yaml(지도 점유 격자 → /api/session → 쿼터뷰 벽 · 미니맵) | 설정·파일 읽기 |
| 54 | holloween_pumpkin (`mapweb`) → 지도 holloween_pumpkin (`p3c17`) | 복제본(tob_bringup/maps · 원본은 backend/maps) | 설정·파일 읽기 |
| 55 | frontend/dist · public/assets (`assets`) → 화면 갱신 (`p8c9`) | 정적 파일 /assets(GLB 모델 3개: 펌킨 · 부우 · 사탕 → 쿼터뷰) | 설정·파일 읽기 |
| 56 | frontend/dist · public/assets (`assets`) → 소리 (audio.js) (`p9s1`) | 정적 파일 /assets/sounds(mp3 59개 · bgm/loops.json → 소리) | 설정·파일 읽기 |
| 57 | level1.yaml (공통 레벨) (`p5c19`) → config/level1.yaml (웹 표시) (`p5c58`) | 파라미터 level_config_path(공통 레벨 → 웹 /api/session) | 설정·파일 읽기 |
| 58 | 환경변수 (서버를 켤 때) (`env`) → robot.yaml (웹 백엔드) (`p5c59`) | ROBOT_CONFIG(기본 robot.yaml 선택) | 설정·파일 읽기 |
| 59 | 환경변수 (서버를 켤 때) (`env`) → robot_sim.yaml (웹 백엔드) (`robotsim`) | ROBOT_CONFIG=robot_sim.yaml(시뮬레이터 선택) | 설정·파일 읽기 |
| 60 | robot_sim.yaml (웹 백엔드) (`robotsim`) → WASD 입력 → Teleop (`p5c9`) | 파라미터 robot_sim.yaml(시뮬레이터 · robot.yaml 대신) | 설정·파일 읽기 |
| 61 | 환경변수 (서버를 켤 때) (`env`) → level1.yaml (공통 레벨) (`p5c19`) | TOB_LEVEL_PATH(공통 레벨 YAML 경로 선택 · 모든 노드 공통) | 설정·파일 읽기 |
| 62 | webcam_map_points.yaml (tools/) (`pts`) → calibrate_webcam.py (tools/) (`calib`) | 파라미터 --points(웹캠 픽셀 ↔ 지도 좌표 짝) | 설정·파일 읽기 |
| 63 | calibrate_webcam.py (tools/) (`calib`) → camera_mapping.yaml (예정) (`p4c36`) | camera_mapping.yaml(호모그래피 보정값 저장 · schema_version 1) | 통신 |
| 64 | pick_candies.py (backend/tools/) (`pick`) → level1.yaml (공통 레벨) (`p5c19`) | 저장(사탕 · 시작 위치 · 탈출문 좌표 → 공통 레벨 YAML) | 통신 |
| 65 | pick_candies.py (backend/tools/) (`pick`) → config/level1.yaml (웹 표시) (`p5c58`) | 저장(탈출문 그림 방향 gate_yaw_rad → 웹 표시 설정 YAML) | 통신 |

## 그리지 않은 것과 이유

- **FastDDS 디스커버리 서버**(1번 페이지 노트): 모든 PC·로봇이 노드·토픽을 찾는 제어 평면이라 선을 그리지 않았다. 데이터 흐름이 아니다.
- **`tob_bringup/config/robots.yaml`, `tob_bringup/rviz/game.rviz`**: 읽는 코드를 찾지 못했다(`robot.yaml`·`safety.yaml` 주석에서 언급만 함). 읽는 곳이 없으니 선도 없다.
- **레벨 YAML의 `extends:` 상속**(level2~5 → level1, level5 → level4): 파일 안의 상속 관계라 노드 안 글씨로만 두었다.
- **`robot_sound_node`의 `heartbeat_radius_m`**: 웹 레벨 설정(`heartbeat_radius_m`)과 "같은 값"으로 맞추지만, 노드가 YAML을 읽지 않고 기본값 2.0을 쓴다. 읽는 흐름이 아니라서 선이 없다.
- **`backend/tools/export_art_preview.py` → `frontend/.art-preview/session.json`**: 개발용 아트 미리보기 전용 산출물이라 시스템 구성에 넣지 않았다.
- **`/api/debug/hud` · `/api/debug/webcam`**: mock·시험 전용 API라 넣지 않았다(10번 페이지 표에는 있다).
- **`/tob/pumpkin/cmd_auto` · `/tob/pumpkin/control_mode`**: 문서에만 있고 발행하는 노드가 없다. 이미 `velocity_gate` 노드 글씨에 이름이 있다.
- **`safety_supervisor_node`**: 구현 전이며 11번 페이지에 이미 그려져 있다(이번 범위 밖).

## 알아둘 점

- **배치는 자동으로 잡았다.** 새 노드는 빈 공간에 넣었고 선은 draw.io가 직교 경로로 그린다. 특히 1번 페이지는 웹 백엔드·`game_manager` 주변에 선이 몰려 라벨이 겹칠 수 있다. draw.io에서 노드나 라벨을 끌어 정리하면 된다.
- **구현 전 표시**: 라벨에 "구현 전"이 붙은 점선(`/robot1/start_ready`·`/robot2/start_ready`를 웹이 구독하는 선, `/robot1/admin_override`를 부우가 구독하는 선)은 코드에 수신자가 없다. 발행하는 쪽만 구현돼 있고, 받는 쪽은 문서(`interfaces.md` §9.8, `robot.yaml` 주석)에만 있다.
- **11번 페이지와의 차이**: 11번(자세하게)의 `BC2 → /robot1/initialpose` 선은 현재 코드와 다르다. 지금은 `boo_controller`가 초기 위치를 알리지 않고 `return_home_node`가 알린다(`control.yaml` 주석, `return_home_node.py`). 11번은 이번 범위가 아니어서 고치지 않았다.
- 이 문서와 그림은 같은 정의에서 만들어서 라벨이 일치한다.
