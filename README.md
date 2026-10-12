# Trick_or_Bot — Pumpkin Run

웹에서 펌킨 로봇(/robot2)을 WASD로 조작해 부우 로봇(/robot1)을 피해 사탕 3개를 모으고 탈출하는 게임.

## 설치 (처음 한 번)

```bash
export TOB_REPO=/home/may/trick_or_bot/Trick_or_Bot  # 자신의 저장소 절대 경로
cd "$TOB_REPO/backend"
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt

cd "$TOB_REPO/frontend"
npm ci
npm run build
```

## 실행

로봇 두 대가 켜져 있고(드라이버·라이다·카메라), 같은 ROS 네트워크에서 토픽이 보이는 상태에서:

```bash
# 처음 한 번 + ros2_ws 코드를 바꿨을 때
source /opt/ros/jazzy/setup.bash
cd "$TOB_REPO/ros2_ws"
colcon build --packages-select tob_interfaces tob_game tob_control tob_safety \
  tob_localization tob_perception tob_bringup
source install/setup.bash

# 터미널 1: 위치추정·탐지·게임·펌킨 게이트·Boo Nav2·웹 서버 전체 (rviz:=true면 두 로봇 RViz도)
ros2 launch tob_bringup system.launch.py rviz:=true
# 터미널 2: safety_supervisor 구현 전 시험용 이동 허가. 사람이 지켜볼 때만. Ctrl+C하면 허가 만료
ros2 launch tob_bringup test_safety.launch.py
```

- 레벨은 `TOB_LEVEL_PATH` → 저장소 소스의 `level1.yaml` 순서로 골라 game_manager와 웹 서버에 같은 경로를 넘긴다.
- 부분만 실행: `localization`·`perception`·`robot`·`game`·`navigation`·`web`을 `:=false`로 끈다.
  예) 펌킨 조작만 `perception:=false navigation:=false`. 하위 launch(`game.launch.py` 등)를 따로 실행해도 된다.
- 언도킹과 RViz `2D Pose Estimate`(두 로봇 각각)는 직접 한다. Boo는 START 전에는 움직이지 않는다.
- 두 지도(`holloween_boo`, `holloween_pumpkin`)의 좌표가 서로 맞지 않아 잡힘 거리는 아직 신뢰할 수 없다.

게임 서버는 `/robot2/cmd_vel`에 직접 발행하지 않는다. 키보드 입력은 `/tob/pumpkin/cmd_request` → `pumpkin_controller`(game_manager가 RUNNING일 때만) → `velocity_gate` → `collision_monitor`(라이다로 벽 앞 전진 정지) → `/robot2/cmd_vel`을 거친다. `collision_monitor:=false`면 게이트가 `/robot2/cmd_vel`에 바로 발행한다.

브라우저에서 **http://<서버 IP>:8000** → GAME START → Level 1 → 게임 시작 → **Enter**

조작: **W/S** 전진·후진, **A/D** 회전, **M** 소리, **G** 개발 정보

## 처음 연결할 때 확인

`backend/config/robot.yaml`과 `ros2_ws/src/tob_safety/config/safety.yaml`(`output_*`)의 토픽 값이 실제 로봇과 같아야 합니다.

```bash
ros2 topic info -v /robot2/cmd_vel                    # 타입(Twist/TwistStamped) → safety.yaml output_stamped
ros2 topic list | grep -E '/robot[12]/(tf|oakd)'      # TF·영상 토픽 이름 → tf_topic, image_topic
```

## 공통 레벨 설정

기준 원본은 [`ros2_ws/src/tob_game/config/levels/level1.yaml`](ros2_ws/src/tob_game/config/levels/level1.yaml)이다.
백엔드·GameManager·좌표 편집 도구·시뮬레이션이 이 `rules/layout`을 읽는다.
백엔드는 ROS 패키지의 순수 Python `level_loader.py`를 같은 저장소에서 불러와 검증하고,
기존 웹 응답 형식으로 변환한다. mock에는 ROS 설치가 필요 없지만 저장소의 `ros2_ws/src/tob_game`은 필요하다.

| 위치 | 소유하는 설정 |
| --- | --- |
| 공통 `level1.yaml` | 레벨 번호·이름, 제한시간·HP·획득 반경, 잡힘 거리·지속시간·피해·쿨다운·동시 판정 우선순위, 두 시작 위치·`yaw_rad`, 사탕 ID·좌표, 탈출존 위치·반경 |
| `backend/config/level1.yaml` | 공통 파일 참조, 표시 지도 참조, 영상 FPS·화면 효과용 심장박동 거리·CCTV 표시·문 그림 방향, **mock 전용** Boo 순찰선 |
| `tob_game/config/game_manager.yaml` | 판정·발행 주기, 입력 유효기간, 허용 관측 출처·좌표계, 결과 로그 경로 등 ROS 운영 설정 |
| 기존 로봇·제어·안전 설정 | 키보드 요청 속도, 안전 상한, 각 계층 watchdog, 토픽·메시지 형식. 역할이 달라 그대로 분리 |

표시 설정의 `level_config_path`·`map_yaml`은 **그 YAML의 부모** 기준이다. 지도 YAML의
`image`도 지도 YAML의 부모 기준이다. 도구의 상대 표시 설정 인자(`config/level1.yaml`)는
`backend/` 기준이며 터미널의 현재 위치에 의존하지 않는다. 임의 위치의 설정은 절대 경로로 지정한다.

같은 컴퓨터에서는 위의 절대 `TOB_LEVEL_PATH`를 모든 터미널에 전달한다. 백엔드·편집 도구·
시뮬레이션은 명시적 `level_path`/`--level-path` → `TOB_LEVEL_PATH` → 표시 YAML 참조 순서,
GameManager launch는 명시적 `level_path` → `TOB_LEVEL_PATH` → `params_file`의 참조 순서로 선택한다.
launch의 상대 레벨 경로는 실제 `params_file`의 부모 기준이다.
`ros2 run`에 외부 `--params-file`을 직접 전달한다면 절대 `level_path`도 지정한다.

GameManager의 기본 설정만 사용하면 **colcon 설치본**을 읽는다. 소스와 설치본은 별개일 수 있으므로
소스를 함께 쓸 때는 위 절대 경로를 지정하고 양쪽 시작 로그의 `공통 레벨` 경로를 확인한다.
설치본으로 배포한다면 변경 후 다시 빌드하고 백엔드도 그 설치본의 절대 경로를 선택해야 한다.
별도 컴퓨터는 같은 경로 문자열로 파일이 공유되지 않는다. **같은 커밋의 레벨 설정·검증 코드**를
배포하고 각 컴퓨터에서 실제 배포 파일을 선택한다.

저장소 밖에서도 다음 명령으로 선택 경로를 확인하고 좌표 도구를 실행할 수 있다.

```bash
PYTHONPATH="$TOB_REPO" "$TOB_REPO/backend/.venv/bin/python" -m backend.app.levels
"$TOB_REPO/backend/.venv/bin/python" "$TOB_REPO/backend/tools/pick_candies.py" \
  "$TOB_REPO/backend/config/level1.yaml" --level-path "$TOB_LEVEL_PATH"
# --start: 펌킨 시작 위치·방향, --gate: 탈출 위치·그림 방향. Tab으로 모드 전환, S 저장.
```

편집 도구는 기존 사탕 ID와 수정하지 않은 설정을 보존한다. 문 그림 방향은 표시 YAML의
`gate_yaw_rad`에만 쓴다. YAML 데이터 검증 후 파일별로 원자 교체하며, PyYAML 저장 과정에서
주석과 서식은 재작성될 수 있다. 편집 중 다른 변경을 발견하면 덮어쓰지 않고 다시 열도록 안내한다.

설정은 **라운드 종료 후 수정하고 다음 실행에 적용**한다. 게임 서버를 재시작하고 GameManager를
READY 상태로 준비한 뒤 웹을 새로고침한다. ROS 운영 파라미터 변경은 해당 노드도 재시작한다.
시뮬레이션 배치를 바꾸면 [월드를 다시 생성하고 시뮬레이터도 재시작](simulation/README.md)한다.
`/api/session`과 `/api/levels`는 서버 시작 스냅샷을 사용하며 진행 중 파일을 다시 읽지 않는다.
백엔드는 다음 START 전에 공통 파일 변경을 발견하면 재시작을 요청한다. GameManager는 기존처럼
START 시 레벨을 읽고 그 회차 동안 고정한다. 운영 중 파일 편집이나 백엔드를 우회한 새 회차 시작을
설정 배포 수단으로 사용하지 않는다. 컴퓨터 간 자동 설정 동기화·실시간 편집은 제공하지 않는다.

실제 모드의 HP·시간·사탕·탈출 가능 여부·결과는 기존 ROS `GameState`를 따른다.
mock도 모든 사탕을 얻고 탈출존 안에 있으면 즉시 성공한다. 문 앞 대기 규칙은 없다.
기존 API/WS의 `front`, `zoneR`, `dwell`, `dw`, `need`는 중심 오프셋 0·공통 반경·대기 없음으로
파생한 호환 필드이며 별도 설정이나 성공 조건이 아니다.

## mock와 회귀 테스트

ROS 없이 mock 서버를 실행할 때는 일반 venv도 가능하다.

```bash
cd "$TOB_REPO/backend"
MOCK=1 .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 운영 YAML을 바꾸지 않는 임시 fixture 시험
cd "$TOB_REPO"
backend/.venv/bin/pip install pytest httpx
backend/.venv/bin/python -m pytest -q backend/test/test_shared_level.py

# ROS launch가 있는 환경: 객체 구성만 검사하며 로봇·Gazebo를 시작하지 않는다.
source /opt/ros/jazzy/setup.bash
source "$TOB_REPO/ros2_ws/install/setup.bash"
python3 -m pytest -q backend/test/test_launch_config.py
```

테스트는 경로 해석·잘못된 설정 거절·웹/ROS 값 일치·회차 스냅샷·실제 모드 판정 분리·mock 탈출·
편집 저장·시뮬레이션 스폰/AMCL 인자 구성을 확인한다. 실물 지도 정렬·센서 지연·안전 정지 확인을 대신하지 않는다.
