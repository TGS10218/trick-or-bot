# Gazebo 시뮬레이션

holloween 맵을 Gazebo 월드로 만들고 TurtleBot4 두 대(/robot1 부우, /robot2 펌킨)를 띄워 실제 로봇 없이 게임을 테스트한다.

## 설치 (처음 한 번)

```bash
sudo apt install ros-jazzy-turtlebot4-simulator ros-jazzy-turtlebot4-navigation
```

## 실행

```bash
# 실행 터미널마다 동일하게 지정한다 (루트 README의 빌드·설치 후).
export TOB_REPO=/home/may/trick_or_bot/Trick_or_Bot
export TOB_LEVEL_PATH="$TOB_REPO/ros2_ws/src/tob_game/config/levels/level1.yaml"
source /opt/ros/jazzy/setup.bash
source "$TOB_REPO/ros2_ws/install/setup.bash"

# 최초 실행 또는 지도·사탕·탈출 배치 변경 후 월드 재생성
"$TOB_REPO/backend/.venv/bin/python" "$TOB_REPO/simulation/tools/map_to_world.py" \
  --level "$TOB_REPO/backend/config/level1.yaml" --level-path "$TOB_LEVEL_PATH" \
  --out "$TOB_REPO/simulation/worlds/holloween.sdf"

# 터미널 1: 시뮬레이터 (Gazebo + 로봇 2대 + 각자 AMCL). 다 뜨는 데 약 40초
ros2 launch "$TOB_REPO/simulation/launch/pumpkin_run_sim.launch.py" \
  backend_config:="$TOB_REPO/backend/config/level1.yaml" level_path:="$TOB_LEVEL_PATH"
# 창 없이: headless:=true

# 터미널 2: game_manager (이 launch는 게임 관리자만 시작)
ros2 launch tob_game game_manager.launch.py level_path:="$TOB_LEVEL_PATH" use_sim_time:=true

# 터미널 3~4: pumpkin_controller, velocity_gate (루트 README의 ros2 run 명령에 아래 인자 추가)
#   둘 다: -p use_sim_time:=true      velocity_gate만: -p output_stamped:=true

# 터미널 5: 게임 서버 (시뮬레이터용 설정)
cd "$TOB_REPO/backend"
ROBOT_CONFIG=robot_sim.yaml .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

브라우저: `http://localhost:8000` (frontend를 `npm run build` 해 둔 경우) 또는 `npm run dev` 후 `http://localhost:5173`.

- 시작 위치는 공통 `ros2_ws/src/tob_game/config/levels/level1.yaml`의 `layout.start_poses`이다.
  `pumpkin` → `/robot2`, `boo` → `/robot1` 매핑과 `yaw_rad`를 스폰·AMCL 초기 위치에 함께 적용한다.
- 지도는 표시 설정 `backend/config/level1.yaml`의 `map_yaml`을 그 파일의 부모 기준으로 읽는다.
  공통 레벨에는 지도 경로가 없다. 기존처럼 시뮬레이션 양쪽 AMCL에 같은 선택 지도를 전달하며,
  실물의 Boo/Pumpkin 지도 파일·origin·resolution·좌표 정렬은 바꾸지 않는다.
- 선택 경로는 launch와 월드 생성 로그에서 확인한다. 명시한 `level_path`/`--level-path`가 우선이며,
  없으면 `TOB_LEVEL_PATH`, 그 다음 표시 설정의 `level_config_path`를 쓴다.
- 맵·배치는 회차 종료 후 수정하고 위 명령으로 월드를 다시 만든 뒤 시뮬레이터·게임 서버를 재시작한다.
  시작 pose는 launch 시 고정되고 월드 표식도 생성 당시 값이다. 실행 중 파일 수정은 반영하지 않는다.
- 월드 바닥의 초록 원 = 사탕 자리, 보라 원 = 공통 탈출존 위치·반경 (AR 확인용, 충돌 없음).
  사탕을 모두 모으고 탈출존 안에 있으면 즉시 성공하며 문 앞 대기는 없다.
- 종료는 터미널 1에서 Ctrl+C (Gazebo 창을 닫아도 전체가 같이 꺼짐)

## 실물과 다른 점 (`backend/config/robot_sim.yaml`, cmd_vel 형식은 velocity_gate의 `output_stamped:=true`)

| 항목 | 시뮬레이터 |
| --- | --- |
| cmd_vel | TwistStamped |
| 카메라 | `oakd/rgb/preview` 320×240 (런치가 raw → compressed로 변환), 내부 파라미터는 camera_info에서 |
| 시간 | 시뮬레이션 시간 (`use_sim_time`). 웹의 "영상 지연" 수치는 의미 없음 |

## 런치가 TurtleBot4 패키지를 고쳐 쓰는 곳

`/opt` 원본은 그대로 두고, 고친 사본을 `$XDG_RUNTIME_DIR/pumpkin_run_overlay`에 만들어 먼저 찾게 한다 (`OVERLAY_PATCHES`).

- 센서 시스템을 로봇이 아니라 월드에서 한 번만 불러옴 → 로봇 두 대에서 Gazebo가 죽던 문제 (Ogre ItemIdentityException)
- 바닥·근접 IR 센서 62 Hz → 10 Hz → 실시간 비율 0.42 → 약 0.7
- Create3 반사 동작 끔 → 실시간보다 느린 시뮬레이터에서 "끼임" 반사가 계속 후진시켜 조작이 막히던 문제 (실물 로봇은 그대로)
- 도킹 스테이션을 로봇 앞이 아니라 뒤에 둠 (원본은 로봇이 독을 바라보는 도킹 상태로 스폰). 두 로봇 모두 독을 등지고 출발

## 실행이 이상할 때

로봇이 안 움직이고 로그에 `Failed to acquire lock`이 보이면, 이전 실행의 노드가 남아 컨트롤러 등록을 막고 있는 것이다.

```bash
pkill -f /opt/ros/jazzy/lib/ ; pkill -f "gz sim"   # 남은 노드 정리
ros2 daemon stop && fastdds shm clean
```

## 알려진 한계

- 이 PC 기준 실시간의 약 0.7배 속도 → 로봇이 실제보다 느리게 움직인다
- AR 위치: 2.7 m에서는 맞고, 1.2 m에서 약 9 cm 어긋남 (AMCL 위치 추정 오차로 추정, 기준 15 cm 이내)
- 부우는 아직 자율 주행하지 않는다 (부우 파트 노드가 붙어야 함)
