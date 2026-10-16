# 🎃 Trick or Bot — Pumpkin Run

> 웹에서 펌킨 로봇을 조종해 술래 로봇 부우를 피해 사탕을 모으고 탈출하는 **실물 로봇 할로윈 술래잡기 게임**

![ROS 2](https://img.shields.io/badge/ROS_2-Jazzy-22314E?logo=ros&logoColor=white)
![TurtleBot4](https://img.shields.io/badge/TurtleBot4-×2-2E7D32)
![YOLOv8n](https://img.shields.io/badge/YOLOv8n-Ultralytics-111F68)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-Three.js-61DAFB?logo=react&logoColor=black)

## 개요

TurtleBot4 두 대가 실제 무대 위에서 술래잡기를 합니다.
플레이어는 브라우저에서 **펌킨**(`/robot2`)을 WASD로 조종하고, **부우**(`/robot1`)는 카메라와 CCTV 웹캠으로 펌킨을 찾아 스스로 쫓아옵니다.
제한 시간 안에 사탕 3개를 모아 탈출구에 도착하면 클리어입니다. 레벨은 1~5까지 있고, 레벨이 오를수록 부우가 똑똑해집니다.

<p align="center">
  <img src="docs/media/full-run-timelapse.gif" width="720" alt="대표 시연: 웹 조작 화면 + 실물 무대">
  <br><sub>▶ <a href="#">전체 시연 영상</a> <!-- TODO: 영상 링크 --></sub>
</p>

## 주요 기능

- 🎮 **웹 원격 조작**: 3D 쿼터뷰 + 펌킨 1인칭 카메라, WASD 조작, HUD(HP·시간·의심 게이지)
- 👻 **자율 추격 부우**: Nav2 순찰·추격, 레벨별 행동 (Lv5 돌진)
- 👁️ **AI 인식**: YOLOv8n으로 펌킨 탐지, 웹캠 2대 CCTV + 호모그래피 위치 추정
- ⚖️ **서버 판정**: 사탕·잡힘·HP·탈출을 `game_manager`만 판정, 웹은 결과만 표시
- 🛡️ **3단계 안전**: 게임 상태 확인 → 속도 제한 → LiDAR 충돌 감시
- 🔋 **자동 회차 전환**: 게임 종료 후 자동 복귀·도킹, 시작 때 자동 언도킹
- 🏆 **기록**: 리더보드·리플레이, 관리자 화면(회차 제어·비상정지)
- 🗂️ **레벨 교체**: 레벨 YAML 5개, 코드 수정 없이 교체

## 시연

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/media/amr-detect-chase.gif" width="360" alt="📷 부우 카메라 탐지 · 추격"><br><b>📷 부우 카메라 탐지 · 추격</b><br><sub>부우 카메라(YOLOv8n)로 펌킨을 찾아 쫓아감</sub></td>
    <td align="center" width="50%"><img src="docs/media/webcam-detect-chase.gif" width="360" alt="🎥 CCTV 웹캠 탐지 · 추격"><br><b>🎥 CCTV 웹캠 탐지 · 추격</b><br><sub>웹캠이 펌킨 위치를 알려 주면 부우가 그쪽으로 이동</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/boo-attack.gif" width="360" alt="👻 부우 공격"><br><b>👻 부우 공격</b><br><sub>가까워지면 잡힘 판정, HP 감소</sub></td>
    <td align="center" width="50%"><img src="docs/media/candy.gif" width="360" alt="🍬 사탕 획득"><br><b>🍬 사탕 획득</b><br><sub>사탕 위치에 도착하면 획득</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/trick-or-treat.gif" width="360" alt="🏠 Trick or Treat"><br><b>🏠 Trick or Treat</b><br><sub>트릿하우스 발판에 일정 시간 머물러 완료</sub></td>
    <td align="center" width="50%"><img src="docs/media/invisibility-cloak.gif" width="360" alt="🫥 투명망토"><br><b>🫥 투명망토</b><br><sub>2 키: 잠시 부우에게 들키지 않음</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/hourglass.gif" width="360" alt="⏳ 모래시계"><br><b>⏳ 모래시계</b><br><sub>1 키: 잠시 타이머와 부우가 멈춤</sub></td>
    <td align="center" width="50%"><img src="docs/media/boo-dash.gif" width="360" alt="💨 부우 돌진 (Lv5)"><br><b>💨 부우 돌진 (Lv5)</b><br><sub>30초마다 펌킨 쪽으로 돌진</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/escape-clear.gif" width="360" alt="🚪 탈출 성공"><br><b>🚪 탈출 성공</b><br><sub>탈출구 도착 → 결과 화면 → 리더보드 등록</sub></td>
    <td align="center" width="50%"><img src="docs/media/auto-docking.gif" width="360" alt="🔋 자동 복귀 · 도킹"><br><b>🔋 자동 복귀 · 도킹</b><br><sub>게임 종료 후 두 로봇이 스스로 도크로 복귀</sub></td>
  </tr>
</table>

<details>
<summary><b>더 보기</b> — 게임 오버 · 의심 게이지 · 충돌 방지 · 관리자 · 리플레이 · 인트로</summary>

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/media/game-over.gif" width="360" alt="💀 게임 오버"><br><b>💀 게임 오버</b><br><sub>HP 0 → 실패 화면</sub></td>
    <td align="center" width="50%"><img src="docs/media/suspicion-hud.gif" width="360" alt="🎚️ 의심 게이지"><br><b>🎚️ 의심 게이지</b><br><sub>게이지가 차면 추적 모드로 전환</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/lidar-stop.gif" width="360" alt="🛡️ 충돌 방지"><br><b>🛡️ 충돌 방지</b><br><sub>벽 앞에서 W를 눌러도 정지 (LiDAR)</sub></td>
    <td align="center" width="50%"><img src="docs/media/admin.gif" width="360" alt="🧑‍✈️ 관리자 화면"><br><b>🧑‍✈️ 관리자 화면</b><br><sub>회차 제어 · 비상정지 · 부우 카메라</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/media/replay.gif" width="360" alt="📼 리플레이"><br><b>📼 리플레이</b><br><sub>클리어 기록 다시 보기</sub></td>
    <td align="center" width="50%"><img src="docs/media/intro.gif" width="360" alt="🎬 인트로"><br><b>🎬 인트로</b><br><sub>게임 시작 영상</sub></td>
  </tr>
</table>

</details>

## 기술 스택

| 분야 | 사용 기술 |
| --- | --- |
| 🤖 **로봇** | ![ROS 2 Jazzy](https://img.shields.io/badge/ROS_2-Jazzy-22314E?logo=ros&logoColor=white) ![TurtleBot4](https://img.shields.io/badge/TurtleBot4-×2-2E7D32?logo=ros&logoColor=white) ![Nav2](https://img.shields.io/badge/Nav2-navigation-1565C0) ![Ubuntu](https://img.shields.io/badge/Ubuntu-24.04-E95420?logo=ubuntu&logoColor=white) |
| 👁️ **인식** | ![YOLOv8n](https://img.shields.io/badge/YOLOv8n-Ultralytics-111F68?logo=ultralytics&logoColor=white) ![OpenCV](https://img.shields.io/badge/OpenCV-homography-5C3EE8?logo=opencv&logoColor=white) ![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?logo=pytorch&logoColor=white) |
| 🖥️ **서버** | ![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) ![WebSocket](https://img.shields.io/badge/WebSocket-010101?logo=socketdotio&logoColor=white) ![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white) |
| 🎮 **웹** | ![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black) ![Three.js](https://img.shields.io/badge/Three.js-000000?logo=threedotjs&logoColor=white) ![Vite](https://img.shields.io/badge/Vite-5-646CFF?logo=vite&logoColor=white) |
| 🛠️ **도구** | ![Git](https://img.shields.io/badge/Git-F05032?logo=git&logoColor=white) ![GitHub](https://img.shields.io/badge/GitHub-181717?logo=github&logoColor=white) ![draw.io](https://img.shields.io/badge/draw.io-F08705?logo=diagramsdotnet&logoColor=white) |

## 시스템 구조

```mermaid
flowchart TB
    subgraph WEB["🌐 웹"]
        P["🎮 플레이어 브라우저<br/>React · Three.js"]
        A["🛡️ 관리자 브라우저"]
    end
    S["🖥️ 게임 서버 (FastAPI)"]
    P <-- "/ws/game" --> S
    A <-- "/ws/admin" --> S

    subgraph PUMPKIN["🎃 펌킨 조작 경로 (3단계 안전)"]
        PC[pumpkin_controller] -- "/tob/pumpkin/cmd_manual" --> VG[velocity_gate]
        VG -- "/robot2/cmd_vel_gate" --> CM["collision_monitor (LiDAR)"]
        CM -- "/robot2/cmd_vel" --> R2["🎃 펌킨 /robot2"]
    end
    S -- "/tob/pumpkin/cmd_request" --> PC

    GM["⚖️ game_manager (판정)"]
    S -- "/tob/game/command (srv)" --> GM
    GM -- "/tob/game/state · /tob/game/event" --> S

    subgraph PERCEPTION["👁️ 인식 (YOLOv8n)"]
        BD["boo_detector"] -- "/tob/perception/pumpkin_detection" --> TL[target_localizer]
        W["📷 webcam_detector ×2"] -- "/tob/webcam{1,2}/perception/pumpkin_detection" --> WL["webcam_localizer (호모그래피)"]
    end

    subgraph BOO["👻 부우"]
        BC["boo_controller (FSM)"] -- "NavigateToPose (action)" --> NAV[Nav2]
        NAV -- "/robot1/cmd_vel" --> R1["👻 부우 /robot1 (OAK-D)"]
    end

    R1 -- "/robot1/oakd/rgb/image_raw/compressed" --> BD
    TL -- "/tob/target/observation" --> GM
    TL -- "/tob/target/observation" --> BC
    WL -- "/tob/target/webcam_observation" --> BC
    GM -- "/tob/game/state" --> BC
    BC -- "/tob/boo/state" --> S
```

- 웹 서버는 `cmd_vel`에 직접 발행하지 않고, 게임 상태·속도·LiDAR 안전 단계를 거칩니다.
- 판정(사탕·잡힘·탈출)은 `game_manager`만 하고 웹은 결과만 그립니다.
- 상세 구성도: [`docs/system_architecture_2.drawio`](docs/system_architecture_2.drawio)

## 폴더 구조

```text
.
├── ros2_ws/src/
│   ├── tob_interfaces     # 메시지 5종 · 서비스 1종
│   ├── tob_game           # game_manager, 레벨 YAML(1~5)
│   ├── tob_control        # 펌킨 조작 · 부우 행동 · 자동 복귀/도킹
│   ├── tob_safety         # velocity_gate, collision_monitor
│   ├── tob_perception     # 웹캠 YOLO 탐지
│   ├── tob_localization   # 위치 추정 · 호모그래피
│   ├── tob_sound          # 효과음
│   └── tob_bringup        # launch 파일 (system.launch.py)
├── backend/               # FastAPI 게임 서버, 기록 DB, 리플레이
├── frontend/              # React · Three.js 게임 화면
├── simulation/            # Gazebo 월드 · 실행 파일
├── tools/                 # 웹캠 보정 도구
└── docs/                  # 구성도 · 인터페이스 · DB 문서
```

## 설치

**요구 환경**: Ubuntu 24.04 · ROS 2 Jazzy · Python 3.12 · Node.js 18+ · NVIDIA GPU(YOLO) · TurtleBot4 2대 · USB 웹캠 2대

```bash
git clone https://github.com/shbong06-sketch/Trick_or_Bot.git && cd Trick_or_Bot
export TOB_REPO=$PWD

# ROS 패키지
source /opt/ros/jazzy/setup.bash
cd ros2_ws && colcon build --symlink-install && source install/setup.bash && cd ..

# 게임 서버 (ROS rclpy를 쓰므로 --system-site-packages)
python3 -m venv --system-site-packages backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt

# 웹 화면
cd frontend && npm ci && npm run build && cd ..
```

> 탐지 모델(`boo.pt`, `web_cam.pt`)은 `ros2_ws/src/tob_perception/models/`에 포함되어 있습니다.

## 실행

로봇 두 대가 켜져 있고(드라이버·LiDAR·카메라), 같은 ROS 네트워크에서 토픽이 보여야 합니다.

**모든 터미널 공통** (새 터미널마다, 또는 `~/.bashrc`에 넣기)

```bash
export TOB_REPO=~/Trick_or_Bot                   # 저장소 절대 경로
source /opt/ros/jazzy/setup.bash
source /etc/turtlebot4_discovery/setup.bash      # 로봇과 같은 디스커버리 서버·도메인
source $TOB_REPO/ros2_ws/install/setup.bash
export ROS_SUPER_CLIENT=False                    # launch 터미널은 False (True면 Nav2 목표 거절)
```

| 환경 변수 | 값 (현재 랩) | 비고 |
| --- | --- | --- |
| `ROS_DOMAIN_ID` | `2` | 로봇과 같아야 함 |
| `RMW_IMPLEMENTATION` | `rmw_fastrtps_cpp` | |
| `ROS_DISCOVERY_SERVER` | `192.168.107.22:11811` | 서버 PC 자신은 `127.0.0.1:11811` |
| `ROS_SUPER_CLIENT` | launch `False` / 확인용 `True` | `ros2 topic list`는 `True` 터미널에서 |

> 디스커버리 서버가 먼저 켜져 있어야 합니다: `fastdds discovery --server-id 0 --ip-address 192.168.107.22 --port 11811`
>
> 처음 설정하거나 토픽이 안 보일 때: [Discovery 설정 가이드](docs/discovery-setup.md)

시작 전에 두 로봇이 도크에 들어가 있어야 합니다. 이미 켜진 같은 노드가 없는지 먼저 봅니다(`ros2 node list`).

### 단계별 실행 (실물 로봇 권장)

한 단계씩 올리고, **확인이 끝난 뒤 다음 터미널을 켭니다.** 확인 명령은 별도의 확인용 터미널(`ROS_SUPER_CLIENT=True`)에서 실행합니다.

| 터미널 | 실행 | 다음 단계로 넘어가는 조건 |
| --- | --- | --- |
| 0 | 디스커버리 서버 (서버 PC) | 두 로봇의 `scan`에 값이 들어옴 |
| 1 | 위치 추정 (지도 · 두 로봇 AMCL) | 두 로봇의 `map_server`가 `active` |
| 2 | 부우 Nav2 · 시작 절차 | 로그에 `시작 절차 READY`, `/robot1/start_ready` = `true` |
| 3 | 펌킨 복귀 Nav2 · 시작 절차 | 로그에 `시작 절차 READY`, `/robot2/start_ready` = `true` |
| 4 | 탐지 · 안전 게이트 · 게임 · 웹 서버 | 브라우저에서 웹 화면이 열림 |
| 5 | 이동 허가 (시험용) | 게임 시작 |

```bash
# 터미널 0 (서버 PC, 한 번만): 로봇을 쓰는 동안 계속 켜 둡니다
fastdds discovery --server-id 0 --ip-address 192.168.107.22 --port 11811
#   확인: 두 로봇 데이터가 실제로 들어오는지 (Ctrl+C로 종료)
ros2 topic hz /robot1/scan
ros2 topic hz /robot2/scan

# 터미널 1: 위치 추정
ros2 launch tob_bringup localization.launch.py
#   확인: 둘 다 active. AMCL의 "Please set the initial pose" 경고는 다음 단계 전까지 정상
ros2 lifecycle get /robot1/map_server
ros2 lifecycle get /robot2/map_server

# 터미널 2: 부우 Nav2 + 시작 절차 (자동 언도킹 → 처음 위치 알림)
ros2 launch tob_bringup navigation.launch.py
#   확인: 로그에 "시작 절차 READY" 후
timeout 5 ros2 topic echo /robot1/start_ready --once

# 터미널 3: 펌킨 복귀 Nav2 + 시작 절차 (터미널 2가 READY가 된 뒤에 켭니다)
ros2 launch tob_bringup pumpkin_nav2.launch.py
#   확인: 로그에 "시작 절차 READY" 후
timeout 5 ros2 topic echo /robot2/start_ready --once

# 터미널 4: 나머지 전부. 이미 켠 부분은 반드시 false로 끕니다
ros2 launch tob_bringup system.launch.py localization:=false navigation:=false pumpkin_nav2:=false

# 터미널 5: 이동 허가 (시험용, 사람이 지켜볼 때만. Ctrl+C면 로봇 정지)
ros2 launch tob_bringup test_safety.launch.py
```

> ⚠️ 터미널 4에서 `localization:=false navigation:=false pumpkin_nav2:=false`를 빼먹으면 같은 노드가 두 번 떠서 오동작합니다. 실수했다면 터미널 4를 끄고 `ros2 node list`로 중복이 없어진 것을 확인한 뒤 다시 켭니다.

- 한 단계에서 막히면 그 터미널만 `Ctrl+C`로 끄고 원인을 고친 뒤 다시 켭니다. 시작 절차가 `FAILED`일 때는 `ros2_ws/src/tob_control/README.md`의 "실패했을 때"를 봅니다.
- 끌 때는 켠 순서의 반대(5 → 1)로 끕니다. 터미널 0의 디스커버리 서버는 계속 켜 둡니다.
- 시작 절차는 켠 뒤 30초 안에 로봇의 `dock_status`를 받아야 합니다. 터미널 0의 `scan` 확인을 건너뛰지 않습니다.


브라우저에서 **http://<서버 IP>:8000** → GAME START → 레벨 선택 → **Enter**

| 키 | 동작 |
| --- | --- |
| W / S | 전진 · 후진 |
| A / D | 회전 |
| M | 소리 켜기/끄기 |
| G | 개발 정보 |

- RViz는 기본으로 꺼져 있습니다. 켜면 RViz 창 2개가 두 로봇의 LiDAR·코스트맵·TF를 Wi-Fi로 받아 네트워크가 끊길 수 있으니, 위치를 직접 확인할 때만 `rviz:=true`로 켭니다. 시작 위치는 `return_home_node`가 자동으로 알려 줍니다.
- 레벨 지정: 모든 터미널에서 `export TOB_LEVEL_PATH=$TOB_REPO/ros2_ws/src/tob_game/config/levels/level2.yaml`을 해 둡니다. 단계별 실행에서는 터미널마다 같은 레벨을 읽어야 시작 위치와 게임 규칙이 맞습니다. 한 번에 실행할 때는 `level_path:=...` 인자로도 됩니다.
- 일부만 실행: `localization` · `perception` · `robot` · `game` · `navigation` · `pumpkin_nav2` · `web`을 `:=false`로 끕니다.
- 로봇 없이 화면만 보기: `cd backend && MOCK=1 .venv/bin/python -m uvicorn app.main:app --port 8000`

## API

| 종류 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/api/levels` | 레벨 목록과 시작 가능 여부 |
| GET | `/api/session?lv=` | 레벨 설정 · 지도 · 카메라 파라미터 (시작 시 1회) |
| GET | `/api/game` | 진행 중인 판이 있는지 (관전 여부) |
| POST | `/api/game/start` · `/api/game/reset` | 회차 시작 · 초기화 |
| POST | `/api/records` | 클리어 기록 저장 (닉네임) |
| GET | `/api/leaderboard?lv=` | 레벨별 순위 |
| GET | `/api/replays/{id}` | 기록의 리플레이 |
| POST | `/api/admin/login` · `/logout` | 관리자 토큰 발급 · 폐기 |
| WS | `/ws/game` | 플레이어: 상태 스냅샷 + 변경분, WASD 입력 |
| WS | `/ws/admin?token=` | 관리자: 회차 제어 · 비상정지 |
| WS | `/ws/video?robot=` | 로봇 카메라 영상 (`pumpkin` · `boo`) |

ROS 메시지·토픽은 [`docs/interfaces.md`](docs/interfaces.md)를 참고하세요.
