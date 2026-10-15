# tob_control

Boo(`/robot1`)의 추격 이동 제어와, 두 로봇(Boo·Pumpkin)의 시작 절차·게임 종료 뒤 도크 복귀를 맡는다.
Nav2가 길찾기와 주행을 하고, 이 패키지는 어디로 갈지 판단해 Nav2에 목표를 보낸다.

| 파일 | 역할 |
|---|---|
| `tob_control/boo_controller_node.py` | Boo의 지휘자. 0.1초마다 입력을 모아 판단하고 Nav2 목표를 보내며 `/tob/boo/state`를 발행 |
| `tob_control/boo_fsm.py` | 순찰·의심·추격·수색 상태 전환만 결정하는 상태기계(ROS를 모르는 순수 Python) |
| `tob_control/nav2_client.py` | Nav2 이동 목표 전송·취소·결과 확인, 제자리 회전(`GestureClient`) |
| `tob_control/capture_monitor.py` | 게임 관리 노드와 같은 규칙으로 잡힘 조건을 Boo 쪽에서 미리 세어 보는 감시 |
| `tob_control/return_home_node.py` | 시작 절차(초기 위치·언도킹), 게임 종료 뒤 도크 복귀·도킹, 다음 시작 준비. Boo·Pumpkin 공용 |
| `tob_control/start_sequence.py` | 시작 절차 상태기계(`StartSequence`)와 두 로봇 도킹 확인(`DockPairGate`). 순수 Python |
| `tob_control/nav2_watchdog.py` | Nav2 lifecycle manager가 active가 안 되면 RESET → STARTUP을 자동으로 다시 요청 |
| `tob_control/pumpkin_controller_node.py` | 웹 키보드 입력을 Pumpkin 이동 요청으로 전달(팀원 작성) |
| `config/control.yaml` | 위 노드들의 숫자 설정(정지 거리, 신뢰도 기준, 순찰 지점, 시작 위치 등) |
| `config/nav2.yaml` | Boo Nav2 설정 |
| `config/nav2_pumpkin.yaml` | Pumpkin 복귀용 경량 Nav2 설정 |
| `test/` | 단위 시험(pytest) |

노드 사이의 연결과 토픽 이름은 `docs/interfaces.md`와 `docs/sdd/sdd_boo.drawio`(N0)에 있다.

## 핵심 동작

- `boo_controller_node`는 `<ns>/start_ready`가 `true`이고, 게임이 RUNNING이며, 안전 허가가 있을 때만 움직인다.
- `return_home_node`는 시작 때 TurtleBot4 표준 순서(도크 확인 → 초기 위치 알림 → 언도킹 → AMCL 위치 검증)를 거쳐 `start_ready`를 `true`로 낸다. 초기 위치(`initialpose`)는 이 노드만 발행한다.
- 게임이 끝나면(CLEARED·FAILED) 같은 주기에 `start_ready`를 `false`로 내리고, 도크 앞까지 Nav2로 이동해 Dock 액션을 호출한다. Pumpkin이 탈출존 안이면 먼저 통로 가운데(map x=-4.6)로 /cmd_vel로 옮긴 뒤(`exit_align_x_m`, 최대 0.4 m) +y로 1.0 m 빠져나온다. 통로는 폭 0.55 m라 벽에 붙은 채 나가면 Nav2가 계획을 못 세운다.
- 도킹이 끝나면 Boo와 Pumpkin이 모두 도킹 상태로 3초 이어지는지 확인한 뒤에만 언도킹하고, 위치 검증을 통과하면 `start_ready`를 다시 `true`로 낸다. 웹은 두 로봇의 `start_ready`가 모두 `true`일 때만 시작 버튼을 허용한다(`docs/interfaces.md` §9.8).
- 레벨은 `/tob/game/state`의 `level`로 정해지고, 레벨마다 `control.yaml`의 `levelN` 블록(순찰 지점 `patrol_points_xy`, 도착하면 한 바퀴 도는 지점 `patrol_spin_indices`,
  무작위 순서 `patrol_random`, 의심 게이지 `suspicion_fill_s`, 속도 `max_speed_mps`)을 적용한다. Lv2는 9개 지점, Lv3는 외곽 루프 10개 지점(3곳에서 한 바퀴),
  Lv4·Lv5는 제자리 회전 5곳을 무작위 순서로 찾아가 한 바퀴씩 돈다(도면: `docs/art-reference/layouts/level-0N-layout.png`). 속도는 레벨이 바뀔 때 Nav2의
  `controller_server`와 `velocity_smoother`에 파라미터로 내며, `level_speed_enabled: false`로 끌 수 있다.
- Lv5는 30초마다 **돌진**한다(`level5.dash_interval_s`). 펌킨이 보이지 않아도 그 순간 `/tob/pumpkin/pose`의 위치로 Nav2 이동하고, 도착하면 좌우로 두리번거린 뒤
  순찰로 돌아간다(수색과 같은 동작). 이동 중 펌킨을 감지하면 기존 추격으로 넘어간다. 속도는 레벨 속도(0.22 m/s) 그대로이고, 투명 망토 중인 펌킨에게도 발동하며,
  모래시계로 멈추면 돌진도 멈췄다가 이어서 간다. 예고음은 `robot_sound_node`가 맡는다.
  **돌진 주기 규칙(2026-10-15 개발팀장·원호 확정)**: ① 돌진을 시작할 때 30초 타이머를 0으로 돌린다. ② 돌진이 끝나는 순간(도착, 순찰 복귀, 펌킨 발견으로 취소)에도 0으로 돌려
  끝난 때부터 30초를 다시 센다. ③ Boo가 펌킨을 의심·추격(SUSPECT·CHASE)하는 동안은 타이머를 세지 않고 0에 고정해, 추격이 끝난 때부터 30초를 센다.
  ④ 모래시계 정지 중과 게임이 진행되지 않는 동안도 세지 않는다. 돌진 목표는 펌킨 위치에서 Boo 쪽으로 `dash_stop_m`(0.6 m) 당긴 지점이다(너무 붙으면 카메라가 펌킨을 놓친다).
  돌진 중 펌킨이 감지되면 돌진 목표는 지워지고 기존 FSM(의심 → 추격)이 이어받는다.
- 웹캠 관측(`/tob/target/webcam_observation`, source `webcam1`·`webcam2`)도 구독한다. Boo 카메라 관측이 유효하면 그것을 쓰고(웹캠 메시지는 버린다), 없을 때만 웹캠 좌표로
  의심·추격·수색을 한다. 웹캠은 거리를 주지 않으므로 잡힘 감시에는 쓰지 않는다.
  받을 웹캠은 레벨마다 `control.yaml`의 `levelN.webcam_sources`로 정한다(Lv2 `webcam2`, Lv3~5 `webcam1`·`webcam2`, 항목이 없는 Lv1은 없음).
  전역 `webcam_sources`가 상한이고, 레벨 목록에 없는 웹캠 메시지는 저장하지 않는다. 실물에서는 레벨에 맞는 웹캠 노드만 실행해 함께 맞춘다.

## 환경과 빌드

필수 환경은 ROS 2 Jazzy, Nav2, TurtleBot4 패키지(`irobot_create_msgs` 포함), colcon이다.

```bash
source /opt/ros/jazzy/setup.bash
cd ~/Trick_or_Bot/ros2_ws
colcon build --symlink-install --packages-select tob_control tob_bringup
source install/setup.bash
```

새 터미널마다 아래를 먼저 실행한다(저장소 경로는 각자 다를 수 있다).

```bash
source /opt/ros/jazzy/setup.bash
[ -f ~/turtlebot4_ws/install/setup.bash ] && source ~/turtlebot4_ws/install/setup.bash
source /etc/turtlebot4_discovery/setup.bash
source ~/Trick_or_Bot/ros2_ws/install/setup.bash
export ROS_SUPER_CLIENT=False      # launch·노드를 실행하는 터미널. topic list 등 확인 전용 터미널만 True
```

**`ROS_SUPER_CLIENT`는 launch·노드를 실행하는 터미널에서 반드시 `False`로 둔다.** 기본값 `True` 그대로 Nav2를 켜면 lifecycle 전환의 응답이 유실되어 bt_navigator가 활성화되지 않고 목표가 "Action server is inactive"로 계속 거절된다.

## 실행 절차 (언제 실행해도 안전한 순서)

실행 전에 한 번 확인한다. 하나라도 아니면 실행하지 않는다.

1. 두 로봇이 **도크에 들어가 있다**(충전 불빛이 켜져 있다). 도크 밖에 있으면 도크 자리를 알릴 수 없어 시작 절차가 실패한다.
2. 같은 노드가 **이미 켜져 있지 않다**: `ros2 node list | grep -E "boo_controller|return_home|nav2_watchdog"`에 아무것도 나오지 않아야 한다. (확인 전용 터미널에서 `ROS_SUPER_CLIENT=True`로 실행. 오래된 ros2 daemon 때문에 안 보이면 `ros2 daemon stop` 뒤 다시 확인한다.)
3. 안전 감독이 없는 시험이면 별도 터미널에서 `ros2 launch tob_bringup test_safety.launch.py`로 이동 허가를 발행한다. 이 터미널을 끄면 1초 안에 허가가 만료되어 Boo가 멈춘다(비상 정지 수단).

**Boo (PC1)**

```bash
# 터미널 1: 위치추정 (Boo의 AMCL, 지도, robot_pose_node)
ros2 launch tob_bringup localization.launch.py pumpkin:=false 2>&1 | tee -i ~/log_loc_$(date +%y%m%d_%H%M%S).txt
# 터미널 2: Boo Nav2 + boo_controller_node + return_home_node + nav2_watchdog
ros2 launch tob_bringup navigation.launch.py 2>&1 | tee -i ~/log_nav_$(date +%y%m%d_%H%M%S).txt
```

**Pumpkin (노드를 켜는 PC)**

```bash
# 위치추정 (Pumpkin의 AMCL, 지도, robot_pose_node)
ros2 launch tob_bringup localization.launch.py boo:=false
# 복귀용 경량 Nav2 + return_home_node + nav2_watchdog
ros2 launch tob_bringup pumpkin_nav2.launch.py
```

감지(`perception.launch.py`)와 게임 관리(`game.launch.py`)는 담당자의 PC에서 켠다.

**정상 시작 확인.** Boo 터미널 2에서 아래 순서의 로그가 나와야 한다.

1. `시작 절차 SET_DOCK_POSE` → `초기 위치로 도크 자리를 알린다` → `언도킹을 요청한다` → `언도킹 끝: 도크 밖`
2. `시작 절차 READY: 위치를 AMCL이 확인했다` → `시작 준비 완료`

Pumpkin은 도크 자리를 아직 재지 않아 `UNDOCK` → `SET_START_POSE` → `READY` 순서다.
`READY`가 나오기 전에는 웹에서 게임을 시작하거나 Pumpkin을 조작하지 않는다. 확인 명령:

```bash
timeout 5 ros2 topic echo /robot1/start_ready --once      # data: true
timeout 5 ros2 topic echo /robot2/start_ready --once      # data: true
```

**정지.** 각 터미널에서 `Ctrl+C`. 실행한 순서의 반대로(Nav2 → 위치추정) 끈다. 끄지 않은 노드가 남으면 다음 실행 때 중복 발행으로 오동작하므로 `ros2 node list`로 다 꺼졌는지 확인한다.

**하지 말 것.** 게임 관리 노드가 켜져 있을 때 `/tob/game/state`를 손으로 `ros2 topic pub`하지 않는다(진짜 `round_id`와 번갈아 들어와 라운드 초기화가 반복된다). RViz의 2D Pose Estimate도 시작 절차가 `FAILED`일 때만 쓴다.

## 실패했을 때

| 로그·상태 | 뜻 | 할 일 |
|---|---|---|
| `시작 절차 FAILED: …` | 도킹 상태를 못 받았거나 위치 검증에 실패 | 메시지를 복사해 두고, 로봇을 도크에 올려 놓은 뒤 노드를 다시 켠다. 위치를 손으로 잡았다면 `ros2 service call /robot1/start_override std_srvs/srv/Trigger` |
| `PAIR_DOCK_FAILED` | 90초 안에 두 로봇의 도킹을 확인하지 못함(언도킹하지 않음) | 두 로봇이 도크에 있는지 `ros2 topic echo /robotN/dock_status --once`로 보고, 맞으면 `/robotN/start_override`로 확인을 다시 시작 |
| `시작 준비 신호(start_ready)를 못 받아 이동하지 않는다` | `return_home_node`가 아직 `READY`가 아님 | `return_home` 로그를 확인 |
| `Nav2 목표 N 결과: REJECTED` | Nav2가 아직 active가 아님 | `nav2_watchdog`이 자동 재시작한다(최대 5번, 약 80초). 안 되면 `ROS_SUPER_CLIENT` 값부터 확인 |
| `[HIT 없음]` | Boo는 잡힘 조건이 맞다고 보는데 게임 관리 노드가 HIT를 안 냄 | 관측의 `frame_id`와 게임 관리 노드 설정(`observation_frame_ids`) 확인 |

## 단위 시험

로봇 없이 컴퓨터에서 실행한다.

```bash
source /opt/ros/jazzy/setup.bash
source ~/Trick_or_Bot/ros2_ws/install/setup.bash
cd ~/Trick_or_Bot/ros2_ws/src/tob_control
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest test -q -p no:cacheprovider \
  --ignore=test/test_copyright.py --ignore=test/test_flake8.py --ignore=test/test_pep257.py
```

2026-10-14 기준 83개가 통과하고 22개가 실패한다. 실패 22개는 모두 팀원의 `test/test_cloak_control.py`이며 시험 설정에 `_min_conf`가 빠진 것이 원인이다. 팀장님이 수정하지 않기로 했다.

## 설정을 바꿀 때

숫자는 코드가 아니라 `config/control.yaml`에서 바꾼다(주석에 근거가 적혀 있다). 바꾼 뒤에는 `colcon build --symlink-install --packages-select tob_control`을 다시 하고 노드를 다시 켠다. 정지 거리(`chase_standoff_m`)는 게임 관리의 잡힘 거리(`rules.capture.distance_m`)와 함께 본다.
