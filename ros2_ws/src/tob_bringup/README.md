# tob_bringup

게임 구성요소(위치추정, Nav2, 감지, 게임 관리, 안전)를 실행하는 launch 파일과 지도, 로봇 설정을 모아 둔다.
노드 자체는 각 패키지(`tob_control`, `tob_localization`, `tob_perception`, `tob_game`, `tob_safety`)에 있고, 이 패키지는 실행만 연결한다.

| 파일 | 역할 | 확인 상태 |
|---|---|---|
| `launch/localization.launch.py` | 지도 서버, 로봇별 AMCL, `robot_pose_node`. `boo:=false` 또는 `pumpkin:=false`로 한쪽만 실행 | 실물 통합 시험에서 사용 |
| `launch/navigation.launch.py` | Boo Nav2 + `boo_controller_node` + `return_home_node` + `nav2_watchdog` | 실물 통합 시험에서 사용 |
| `launch/pumpkin_nav2.launch.py` | Pumpkin 복귀용 경량 Nav2 + `return_home_node` + `nav2_watchdog` | 모의 시험까지(실물은 통합 시험 예정) |
| `launch/perception.launch.py` | 감지 노드, `target_localizer_node`(웹캠 선택) | 감지 담당 |
| `launch/game.launch.py` | `game_manager`, `pumpkin_controller` | 게임 담당 |
| `launch/test_safety.launch.py` | 안전 감독 구현 전 시험용: 두 로봇의 이동 허가를 발행 | 시험용, 운용에는 쓰지 않음 |
| `launch/system.launch.py`, `launch/robot.launch.py` | 중앙 PC 전체 구성(위 launch를 모두 포함, `pumpkin_nav2` 포함), 로봇별 안전 구성(`velocity_gate`·Collision Monitor) | 아직 통합 시험에서 쓰지 않음 |
| `maps/holloween_boo.*`, `maps/holloween_pumpkin.*` | 지도(두 지도의 좌표계는 같다) | |
| `config/robots.yaml`, `rviz/game.rviz` | 로봇 설정, RViz 설정 | |

## 환경과 빌드

```bash
source /opt/ros/jazzy/setup.bash
cd ~/Trick_or_Bot/ros2_ws
colcon build --symlink-install --packages-select tob_control tob_bringup
source install/setup.bash
```

새 터미널마다 ROS, TurtleBot4 워크스페이스(있다면), `/etc/turtlebot4_discovery/setup.bash`, `ros2_ws/install/setup.bash`를 순서대로 source한다.
**launch를 실행하는 터미널은 `ROS_SUPER_CLIENT=False`**, `ros2 topic list` 같은 확인 전용 터미널만 `True`로 둔다. `True`로 Nav2를 켜면 lifecycle 전환 응답이 유실되어 목표가 거절된다.
레벨을 정하려면 `export TOB_LEVEL_PATH=~/Trick_or_Bot/ros2_ws/src/tob_game/config/levels/level1.yaml`처럼 절대 경로를 준다(비우면 `level1.yaml`).

## 실행 순서 (두 PC 구성)

중앙 PC 한 대에서 모두 켤 때는 아래 1~6번 대신 `ros2 launch tob_bringup system.launch.py` 하나로 실행한다(루트 README의 "실행" 참고). 아래는 PC를 나눠 켤 때의 순서다.

시작 전에 두 로봇이 도크에 들어가 있어야 한다. 이미 켜진 같은 노드가 없는지 먼저 본다.

```bash
ros2 node list | grep -E "amcl|bt_navigator|boo_controller|return_home|game_manager"   # 확인 전용 터미널(ROS_SUPER_CLIENT=True)
```

| 순서 | 어디서 | 명령 |
|---|---|---|
| 1 | Boo PC | `ros2 launch tob_bringup localization.launch.py pumpkin:=false` |
| 2 | Boo PC | `ros2 launch tob_bringup navigation.launch.py` |
| 3 | Pumpkin 노드를 켜는 PC | `ros2 launch tob_bringup localization.launch.py boo:=false` |
| 4 | 같은 PC | `ros2 launch tob_bringup pumpkin_nav2.launch.py` |
| 5 | 감지 담당 PC | `ros2 launch tob_bringup perception.launch.py` |
| 6 | 게임 관리 PC | `ros2 launch tob_bringup game.launch.py` |
| 별도 | 안전 감독이 없을 때만, 별도 터미널 | `ros2 launch tob_bringup test_safety.launch.py` |

**준비 완료 확인.** 2번과 4번 launch의 로그에 `시작 절차 READY`가 나오고, 아래 두 값이 모두 `true`가 된 뒤에 웹에서 게임을 시작한다.

```bash
timeout 5 ros2 topic echo /robot1/start_ready --once
timeout 5 ros2 topic echo /robot2/start_ready --once
```

`READY`가 나오기 전에 게임을 시작하거나 Pumpkin을 조작하지 않는다(Pumpkin 조작은 `start_ready`를 기다리지 않는다).

**정지.** 실행한 순서의 반대로 각 터미널에서 `Ctrl+C`한다. 다 꺼졌는지 `ros2 node list`로 확인한다.

## launch 인자

| launch | 인자 | 기본값 | 설명 |
|---|---|---|---|
| `localization` | `boo`, `pumpkin` | `true` | 해당 로봇의 위치추정 실행 여부 |
| `localization` | `boo_map`, `pumpkin_map` | 패키지의 지도 | 지도 파일(yaml) 경로 |
| `navigation` | `namespace` | `robot1` | Boo 네임스페이스 |
| `navigation` | `return_home` | `true` | 복귀·시작 절차 노드 실행 여부. `false`면 `boo_controller`가 `start_ready`를 기다리지 않아야 한다(RViz로 위치를 직접 찍는 시험) |
| `navigation` | `nav2_watchdog` | `true` | Nav2 자동 재시작 감시 |
| `navigation` | `nav2_params`, `control_params`, `level_path` | 패키지 설정 | 설정 파일 경로 |
| `pumpkin_nav2` | `namespace` | `robot2` | Pumpkin 네임스페이스 |
| `pumpkin_nav2` | `return_home`, `nav2_watchdog` | `true` | 위와 같음 |
| `pumpkin_nav2` | `cmd_vel_topic` | `cmd_vel` | Nav2 속도 명령 토픽(`cmd_vel_gate`로 바꾸면 안전 경로를 거침) |
| `game` | `level_path`, `control_params` | 비움, 패키지 설정 | 비우면 `TOB_LEVEL_PATH`를 쓴다 |
| 공통 | `use_sim_time` | `false` | 시뮬레이션이면 `true` |

## 안 될 때

- Nav2 목표가 "Action server is inactive"로 거절된다: 그 터미널의 `ROS_SUPER_CLIENT` 값을 확인한다(`False`여야 한다). 첫 시작 실패는 `nav2_watchdog`이 자동으로 다시 시작한다(최대 5번).
- `ros2 topic list`에 토픽이 안 보인다: 확인 전용 터미널을 `ROS_SUPER_CLIENT=True`로 열고, 그래도 안 보이면 `ros2 daemon stop` 후 다시 본다.
- 시작 절차 `FAILED`·`PAIR_DOCK_FAILED`: 자세한 조치는 `ros2_ws/src/tob_control/README.md`의 "실패했을 때"를 본다.
- 노드를 끄지 않고 다시 켜면 같은 이름의 노드가 중복 발행되어 오동작한다. 항상 먼저 `ros2 node list`로 확인한다.
