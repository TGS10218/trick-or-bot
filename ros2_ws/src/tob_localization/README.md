# tob_localization

TF에서 로봇 자세를 제공하고, 부우 탐지와 로봇 자세를 결합하거나 웹캠 탐지를 지도 좌표로 변환한다.

| 파일 | 역할 |
|---|---|
| `tob_localization/robot_pose_node.py` | 로봇별 TF → 지도 자세 |
| `tob_localization/target_localizer_node.py` | 부우 탐지 + 두 로봇 자세 → 펌킨 위치·평면 거리 |
| `tob_localization/webcam_localizer_node.py` | 웹캠 bbox 하단 중앙 → 호모그래피 지도 XY |
| `config/amcl.yaml` | 두 `robot_pose_node`의 설정; AMCL 자체의 설정은 아님 |
| `config/camera_mapping.yaml` | 카메라별 보정·해상도·유효 영상 영역 |
| `test/` | TF·시각 결합·보정·발행 계약 테스트 |

## 환경과 빌드

필수 환경은 ROS 2 Jazzy, colcon, TF2, NumPy, OpenCV, PyYAML이며 테스트에는 pytest가 필요하다.
ROS 의존성은 `package.xml`을 기준으로 준비한다. 로봇 자세를 사용하려면 각 로봇의
드라이버·오도메트리·AMCL과 `map → odom → base_link` TF가 필요하다.

저장소 루트에서 시작한다. 배포는 일반 빌드, 개발은 `--symlink-install`을 추가한다.

```bash
source /opt/ros/jazzy/setup.bash
cd ros2_ws
colcon build --packages-up-to tob_localization
source install/setup.bash
cd ..
```

새 터미널마다 ROS와 `ros2_ws/install/setup.bash`를 source한다.
로봇과 같은 `ROS_DOMAIN_ID` 및 discovery 설정을 사용하고 PC·로봇 시계를 동기화한다.
TurtleBot4 AMCL 실행 시 해당 워크스페이스의 `install/setup.bash`도 source한다.
설정을 수정하면 다시 빌드한다.

## 배포 실행

### 로봇 자세와 부우 탐지 결합

두 로봇이 같은 지도 좌표 기준을 사용하도록 AMCL과 초기 위치를 준비한다.
`frame_id=map`이 같아도 지도 origin·방향이 다르면 직접 거리를 계산할 수 없다.
기존 bringup은 서로 다른 로봇 지도를 사용하므로 공통 좌표 정렬을 먼저 확인한다.
AMCL이 실행 중이면 중복 실행하지 않는다.

부우와 펌킨의 자세 노드를 각각 별도 터미널에서 실행한다.

```bash
ros2 run tob_localization robot_pose_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_localization)/config/amcl.yaml" \
  -r __ns:=/robot1 -r /tf:=/robot1/tf -r /tf_static:=/robot1/tf_static
```

```bash
ros2 run tob_localization robot_pose_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_localization)/config/amcl.yaml" \
  -r __ns:=/robot2 -r /tf:=/robot2/tf -r /tf_static:=/robot2/tf_static
```

[부우 탐지 노드](../tob_perception/README.md)를 실행한 뒤 별도 터미널에서 결합 노드를 실행한다.

```bash
ros2 run tob_localization target_localizer_node
```

자세는 `/tob/boo/pose`, `/tob/pumpkin/pose`에 `geometry_msgs/msg/PoseStamped`로 발행한다.
결합 노드는 `/tob/perception/pumpkin_detection`을 받아 `/tob/target/observation`에 발행한다.
TF 시각을 유지하며 누락·만료·중복·잘못된 자세는 발행하지 않는다.
기본 자세 조회 주기는 최대 10Hz, TF 만료는 1초, 미래 허용은 0.1초다.

결합 노드의 기본 탐지·자세 만료는 각각 1초, 탐지와 자세의 최대 시각 차이는 0.5초,
두 자세 사이 최대 차이는 0.3초다. 자세 이력은 5초·로봇별 최대 100개다.
`-p pose_timeout_s:=...`처럼 시작 시 조정하며 이 값들은 실장비 정확도 합격 기준이 아니다.
탐지 시각에 가장 가까운 유효 자세를 선택하고 두 로봇 기준점 사이 평면 거리를 계산한다.

### 웹캠 지도 좌표

현재 기본 보정 파일에는 **webcam2만** 있다. webcam1 실행에는 해당 카메라 보정이 필요하다.
보정과 탐지의 source·frame·640×480 해상도·영상 처리 조건이 일치해야 한다.
현재 변환은 bbox 하단 중앙을 높이 0.35m의 보정 평면에 대응시킨다.
카메라 위치·각도·대표점 조건이 바뀌면 재보정한다.

[webcam2 탐지 노드](../tob_perception/README.md)를 실행한 뒤 별도 터미널에서 실행한다.
아래 1초는 실행 예시이며 소비자의 허용 지연에 맞춰 조정한다.

```bash
ros2 run tob_localization webcam_localizer_node --ros-args \
  -r __ns:=/tob/webcam2 -p camera_id:=webcam2 \
  -p detection_timeout_s:=1.0 -p use_sim_time:=false
```

기본 파일은 패키지 share의 `config/camera_mapping.yaml`이다.
외부 보정은 `-p calibration_file:=/absolute/path/camera_mapping.yaml`로 지정한다.
`detection_timeout_s`는 양수로 명시해야 하며 `use_sim_time=true`는 허용하지 않는다.
입력은 `/tob/webcam2/perception/pumpkin_detection`, 출력은 `/tob/target/webcam_observation`이다.
현재 독립 검증점 4개의 저장된 RMSE는 약 0.127m, 최대 오차는 약 0.196m이며 운영 합격은 미판정이다.

### 출력 사용 규칙

두 관측 출력은 `tob_interfaces/msg/TargetObservation`이다.
자세·관측 QoS는 `RELIABLE / VOLATILE / KEEP_LAST / depth=1`이다.

- `detected`는 시각 탐지 여부, `map_valid`는 위치 결합 또는 좌표 변환 성공 여부다.
- `map_valid=false`이면 위치·거리를 사용하지 않는다. 기본 거리 0은 실제 근접 거리가 아니다.
- 웹캠 관측은 지도 XY만 제공하며 `distance_m=0`은 거리를 제공하지 않는다는 뜻이다.
- 관측 header는 원본 영상 시각·frame을 유지한다. 위치 header는 지도 frame과 사용한 위치 시각이다.
- 오래된·중복·역순 탐지는 발행하지 않는다. 새 입력이 없으면 과거 관측을 재발행하지 않는다.
- 정상 미탐지는 무효 위치로 발행한다. 탐지는 유효하지만 위치를 계산할 수 없으면
  탐지 정보를 유지하고 `map_valid=false`로 발행한다. 웹캠의 잘못된 입력은 발행하지 않는다.

## 개발 테스트

빌드 환경을 source한 뒤 저장소 루트에서 실행한다. 실물 로봇·USB·GPU 없이 합성 입력과
실제 ROS 메시지·DDS를 사용한다. 일부 테스트는 자체 domain을 지정하며,
아래 73도 실장비와 겹치지 않는 개발용 domain으로 선택한다.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
ROS_DOMAIN_ID=73 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOG_DIR=/tmp/tob-localization-tests \
PYTHONPATH="$PWD/ros2_ws/src/tob_localization:$PYTHONPATH" \
python3 -m pytest -q -p no:cacheprovider \
  ros2_ws/src/tob_localization/test/test_robot_pose_node.py \
  ros2_ws/src/tob_localization/test/test_target_localizer_node.py \
  ros2_ws/src/tob_localization/test/test_webcam_localizer_node.py \
  ros2_ws/src/tob_localization/test/test_webcam_publication.py
```

보정 도구 회귀 테스트:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tools/test_calibrate_webcam.py
```

`test/test_webcam_process.py`는 현재 누락된 localization `conftest.py`의 `json_value`와
`--webcam-process` 등의 옵션에 의존한다. 지원 파일 복원 전에는 위 테스트 목록에 포함하지 않는다.
기능 테스트 통과는 실물 정확도·PC 간 지연 검증을 대신하지 않는다.

실장비 확인은 아래 명령을 각각 실행한다.

```bash
ros2 topic echo /tob/boo/pose --once
ros2 topic echo /tob/pumpkin/pose --once
ros2 topic echo /tob/target/observation --once
ros2 topic echo /tob/target/webcam_observation --once
ros2 run tf2_ros tf2_echo map base_link --ros-args \
  -r /tf:=/robot1/tf -r /tf_static:=/robot1/tf_static
```

위치가 없으면 AMCL 활성 상태·초기 위치·TF remapping을 확인한다.
관측이 계속 무효면 입력의 frame·시각·갱신율·공통 지도·웹캠 유효 영역을 확인한다.
노드 종료는 Ctrl+C다. 공통 메시지 계약은 [interfaces.md](../../../docs/interfaces.md)를 따른다.
