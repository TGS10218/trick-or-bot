# 탐지 및 로봇 위치 노드 실행 가이드

기준일: 2026-10-11. ROS 2 Jazzy와 현재 구현을 기준으로 정리한다.

## 1. 구현 범위

| 구성 | 현재 기능 |
|---|---|
| `tob_perception/detector.py` | PT 모델을 GPU에 한 번 로딩하고 이미지 추론 결과 반환 |
| `boo_detector_node` | Boo 압축 RGB 구독, 최고 신뢰도 Pumpkin 선택, 정규화 탐지 결과 발행 |
| 탐지 디버그 | `--debug` 지정 시 박스·클래스·신뢰도를 그린 JPEG 영상 발행 |
| `robot_pose_node` | 로봇별 TF 버퍼에서 지도 자세 조회, 새 시각의 유효한 위치를 최대 10Hz 발행 |
| `target_localizer_node` | 두 위치 버퍼에서 탐지 시각에 가까운 샘플 선택, 평면 거리·최종 관측 발행 |
| 배포 구성 | 모델·YAML 설치 및 Detector·RobotPoseNode의 실행 진입점 등록 |

Localizer는 4단계 로직·테스트 구현을 완료했으며 현재 Python 모듈로 직접 실행한다. 전용 YAML·ros2 run 실행 진입점 연결은 5단계에서 진행한다. 두 로봇 실장비의 거리 정확도 검증은 아직 완료하지 않았다. 웹캠 탐지 및 통합 bringup launch도 현재 실행 범위에 포함하지 않는다.

현재 detector는 전체 영상에서 클래스·신뢰도 기준을 통과한 대상 중 하나를 선택한다. Bbox 크기나 화면 영역을 추가 탐지 조건으로 사용하지 않는다.

## 2. 로봇 및 토픽 계약

| 역할 | namespace | TF 입력 | 위치 출력 |
|---|---|---|---|
| Boo | `/robot1` | `/robot1/tf`, `/robot1/tf_static` | `/tob/boo/pose` |
| Pumpkin | `/robot2` | `/robot2/tf`, `/robot2/tf_static` | `/tob/pumpkin/pose` |

| 토픽 | 자료형 | 설명 |
|---|---|---|
| `/robot1/oakd/rgb/image_raw/compressed` | `sensor_msgs/msg/CompressedImage` | 탐지 입력 |
| `/tob/perception/pumpkin_detection` | `tob_interfaces/msg/TargetObservation` | 시각 탐지 결과 |
| `/tob/perception/debug/image/compressed` | `sensor_msgs/msg/CompressedImage` | 선택적 JPEG 디버그 영상 |
| `/tob/boo/pose`, `/tob/pumpkin/pose` | `geometry_msgs/msg/PoseStamped` | 각 로봇의 지도 위치·방향 |
| `/tob/target/observation` | `tob_interfaces/msg/TargetObservation` | 탐지와 지도 위치·평면 거리를 결합한 최종 관측 |

프로젝트의 탐지·디버그·위치·최종 관측 출력 QoS는 `RELIABLE / VOLATILE / KEEP_LAST / depth=1`이다. 원본 카메라의 발행 QoS는 구독자와 호환되어야 한다. TF listener는 TF용 QoS를 사용한다.

## 3. 사전 준비 및 빌드

필요한 환경:

- ROS 2 Jazzy, 빌드된 `turtlebot4_navigation` 및 Nav2 위치추정 구성.
- 현재 PC의 GPU 0번과 CUDA 사용 가능한 PyTorch, Ultralytics, NumPy, OpenCV.
- 로봇 드라이버·오도메트리·라이다 실행 및 ROS 네트워크 연결.
- 테스트 PC와 두 로봇의 동일한 ROS 도메인 및 동기화된 시계.

아래 명령은 저장소가 `~/Trick_or_Bot`, TurtleBot4 워크스페이스가 `~/turtlebot4_ws`에 있는 환경의 예시다. 다른 PC에서는 경로와 도메인을 실제 환경에 맞춘다. Python 가상환경을 사용한다면 먼저 해당 환경을 활성화한다.

```bash
source /opt/ros/jazzy/setup.bash
source ~/turtlebot4_ws/install/setup.bash
cd ~/Trick_or_Bot/ros2_ws
colcon build --symlink-install --packages-up-to tob_perception tob_localization
source install/setup.bash
```

모델은 빌드 과정에서 학습하거나 변환하지 않고 패키지 share 경로에 설치한다. 빌드만으로 CUDA 사용 가능 환경이 보장되지는 않으므로 실행 환경에서 확인한다.

```bash
python3 -c 'import torch; print("CUDA available:", torch.cuda.is_available()); print("GPU count:", torch.cuda.device_count())'
```

이후 **명령을 실행하는 모든 터미널**에서 다음 환경을 적용한다.

```bash
source /opt/ros/jazzy/setup.bash
source ~/turtlebot4_ws/install/setup.bash
source ~/Trick_or_Bot/ros2_ws/install/setup.bash
export ROS_DOMAIN_ID=2
```

## 4. 위치추정 준비

탐지만 검사할 때는 카메라와 detector만 필요하다. RobotPoseNode를 검사할 때는 각 로봇의 `map → odom → base_link` TF 연결이 필요하며 detector나 localizer는 필요하지 않다.

`/map` 지도 데이터와 TF의 `map` 프레임은 별개다. 지도 서버가 지도 데이터를 발행하고 AMCL이 `map → odom`을, 로봇 오도메트리가 `odom → base_link`를 제공한다.

현재 TurtleBot4 위치추정 launch:

```text
~/turtlebot4_ws/src/turtlebot4/turtlebot4_navigation/launch/localization.launch.py
```

이 launch는 namespace별 `map_server`, `amcl`, `lifecycle_manager_localization`을 실행한다. 기본 설정은 `map`, `odom`, `base_link`, 상대 토픽 `scan`, `tf_broadcast: true`를 사용한다. 로봇 드라이버가 이미 실행 중이면 중복 실행하지 않는다.

### 4.1 지도 선택

두 로봇 위치로 거리를 계산하려면 지도 좌표 기준이 실제로 일치해야 한다. 저장소의 두 게임 지도는 origin이 다르다.

| 지도 | origin |
|---|---|
| `backend/maps/holloween_boo.yaml` | `[-4.859, -4.126, 0.0]` |
| `backend/maps/holloween_pumpkin.yaml` | `[-5.015, -2.364, 0.0]` |

아래는 좌표 연결 테스트를 위해 동일한 `holloween_boo.yaml`을 사용하는 예시다. 실제 게임용 지도 선택·정렬은 별도로 확정한다. 두 지도의 frame_id가 모두 map이어도 직접 거리 계산이 가능하다는 뜻은 아니다.

### 4.2 로봇별 AMCL 실행

Boo 터미널:

```bash
ros2 launch turtlebot4_navigation localization.launch.py \
  namespace:=robot1 \
  map:="$HOME/Trick_or_Bot/backend/maps/holloween_boo.yaml" \
  use_sim_time:=false \
  use_composition:=False
```

Pumpkin 터미널:

```bash
ros2 launch turtlebot4_navigation localization.launch.py \
  namespace:=robot2 \
  map:="$HOME/Trick_or_Bot/backend/maps/holloween_boo.yaml" \
  use_sim_time:=false \
  use_composition:=False
```

이미 해당 위치추정 구성이 실행 중이면 위 launch를 중복 실행하지 않는다. 위치 테스트를 위해 `nav2.launch.py`의 이동 제어나 `slam.launch.py`를 추가 실행할 필요는 없다.

AMCL 활성 상태와 라이다 연결을 확인한다. `topic hz`는 지속 실행 명령이므로 각각 실행하고 Ctrl+C로 종료한다.

```bash
ros2 lifecycle get /robot1/amcl
ros2 lifecycle get /robot2/amcl
ros2 topic info /robot1/scan --verbose
ros2 topic info /robot2/scan --verbose
```

AMCL은 active 상태여야 한다. RViz의 `2D Pose Estimate`로 각 로봇의 지도상 초기 위치를 지정하고, 도구의 초기 위치 토픽을 `/robot1/initialpose`, `/robot2/initialpose`로 각각 설정한다. 지도 표시 토픽은 `/robot1/map`, `/robot2/map`, Fixed Frame은 `map`이다.

TF 확인은 로봇별로 수행한다.

```bash
ros2 run tf2_ros tf2_echo map base_link --ros-args \
  -r /tf:=/robot1/tf \
  -r /tf_static:=/robot1/tf_static
```

Pumpkin 확인 시 두 remapping의 `robot1`을 `robot2`로 바꾼다. map 프레임이 없다는 메시지가 계속되면 RobotPoseNode 실행 전에 AMCL 활성화·초기 위치·scan·TF 연결을 확인한다.

## 5. 로봇 위치 노드 실행 및 사용

같은 노드를 **두 개의 별도 프로세스**로 실행한다. Namespace만 지정해도 `/tf`가 자동 분리되는 것은 아니므로 remapping을 함께 전달한다.

Boo 터미널:

```bash
ros2 run tob_localization robot_pose_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_localization)/config/amcl.yaml" \
  -r __ns:=/robot1 \
  -r /tf:=/robot1/tf \
  -r /tf_static:=/robot1/tf_static
```

Pumpkin 터미널:

```bash
ros2 run tob_localization robot_pose_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_localization)/config/amcl.yaml" \
  -r __ns:=/robot2 \
  -r /tf:=/robot2/tf \
  -r /tf_static:=/robot2/tf_static
```

위치 노드 설정은 `tob_localization/config/amcl.yaml`에 통합되어 있으며 `/robot1/robot_pose_node`, `/robot2/robot_pose_node`의 정확한 이름으로 매칭된다. Namespace나 노드명을 변경하면 맞는 YAML 항목 또는 필수 pose_topic을 별도로 지정해야 한다. 이 파일의 현재 실행 설정은 위치 제공 노드용이다. AMCL 자체는 앞서 실행한 TurtleBot4 launch의 `localization.yaml` 설정을 계속 사용한다.

| 파라미터 | 기본 설정 |
|---|---|
| `map_frame` / `base_frame` | `map` / `base_link` |
| `publish_rate_hz` | 10.0 |
| `tf_max_age_s` | 1.0 |
| `tf_future_tolerance_s` | 0.1 |
| `pose_topic` | 로봇별 `/tob/boo/pose`, `/tob/pumpkin/pose` |

1.0초와 0.1초는 조정 가능한 초기 기준이며 게임 판정 정확도로 검증된 값이 아니다. 변경은 실행 명령 뒤에 `-p tf_max_age_s:=2.0`처럼 추가하고 노드를 재실행한다.

노드는 최신 공통 시각의 map-to-base 변환을 대기 없이 조회한다. PoseStamped의 시각은 반환된 TF 시각이며 현재 시각으로 덮어쓰지 않는다. 같은 시각의 결과, 만료된 TF, 너무 먼 미래 시각, 비유한 좌표와 무효 회전은 발행하지 않는다. 따라서 출력은 최대 10Hz이며 입력 상태에 따라 낮아지거나 중단될 수 있다.

확인 터미널에서 다음 명령을 각각 사용한다.

```bash
ros2 topic echo /tob/boo/pose --once
ros2 topic echo /tob/pumpkin/pose --once
```

```bash
ros2 topic hz /tob/boo/pose
```

Pumpkin 갱신율은 `/tob/pumpkin/pose`로 확인한다. 소비 노드는 위치의 frame_id·원본 시각·최신성을 검사해야 하며 발행 중단 후 마지막 위치를 새 위치처럼 계속 사용하지 않는다.

## 6. 탐지 노드 실행 및 사용

일반 탐지:

```bash
ros2 run tob_perception boo_detector_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_perception)/config/detectors.yaml"
```

디버그 영상 포함 탐지:

```bash
ros2 run tob_perception boo_detector_node --debug --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_perception)/config/detectors.yaml"
```

둘은 대체 실행 방법이다. 같은 입력·출력에 detector를 두 번 실행하지 않는다.

| 파라미터 | YAML 기본값 |
|---|---|
| `model_path` | `models/yolo11n_boo.pt` |
| `device` | 0 |
| `target_class_id` | 0, Pumpkin |
| `confidence_threshold` | 0.5 |
| `image_topic` | `/robot1/oakd/rgb/image_raw/compressed` |
| `detection_topic` | `/tob/perception/pumpkin_detection` |
| `source` | `boo_camera` |

코드의 model_path 기본값은 빈 문자열이므로 YAML 또는 명시적 경로 설정이 필요하다. 상대 경로는 현재 작업 폴더가 아니라 설치된 tob_perception share 기준이다. 외부 PT 모델은 절대 경로로 지정한다.

모델·신뢰도 변경 예시:

```bash
ros2 run tob_perception boo_detector_node --debug --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_perception)/config/detectors.yaml" \
  -p model_path:=models/yolov8n_boo.pt \
  -p confidence_threshold:=0.7
```

파라미터는 시작 시 적용되며 변경 시 재실행한다. GPU 사용 불가 또는 잘못된 모델·클래스 설정이면 시작을 중단한다.

탐지 결과 확인:

```bash
ros2 topic echo /tob/perception/pumpkin_detection
```

| 결과 필드 | 사용 규칙 |
|---|---|
| `detected` | 정상 프레임에서 대상 클래스·신뢰도 기준을 통과하면 true, 없으면 false |
| `confidence` | 선택한 최고 신뢰도 대상의 값 |
| bbox 필드 | 원본 RGB 기준 정규화한 중심·너비·높이, 범위 0~1 |
| `header` | 원본 영상 촬영 시각과 frame_id |
| `map_valid` | 탐지 단계에서는 항상 false |
| `target_position`, `distance_m` | 현재 탐지 출력에서는 무효이므로 사용 금지 |

미탐지 시 신뢰도·박스는 0이다. 영상 디코딩·추론 실패는 정상 미탐지로 위장하지 않고 해당 프레임의 발행을 생략한다. 카메라 중단 시 과거 결과를 재발행하지 않는다.

## 7. 디버그 화면 확인

--debug로 실행한 뒤 다음 토픽의 연속 발행을 확인한다.

```bash
ros2 topic hz /tob/perception/debug/image/compressed
```

영상 뷰어가 설치된 환경에서는 다음을 실행한다.

```bash
ros2 run rqt_image_view rqt_image_view
```

뷰어에서 `/tob/perception/debug/image`의 compressed transport를 선택한다. 뷰어에 따라 `/tob/perception/debug/image/compressed` 항목으로 보일 수 있다. 압축 영상 transport 지원이 필요하다.

출력 타입은 raw Image가 아닌 CompressedImage이며 JPEG format은 `bgr8; jpeg compressed bgr8`이다. 미탐지 프레임도 발행하므로 대상이 사라져도 화면은 갱신되어야 한다. 화면만 멈춘 경우 입력 카메라, 정식 탐지 출력, 디버그 출력의 Hz와 노드 오류 로그를 각각 확인한다.

## 8. Localizer 실물 테스트

### 8.1 필요한 입력 노드

각 로봇의 드라이버·오도메트리·AMCL, 두 robot_pose_node와 Boo의 boo_detector_node가 실행 중이어야 한다. 두 로봇은 실제로 동일한 지도 기준과 동기화된 시계를 사용해야 한다.

3절의 환경 설정을 적용한 터미널에서 입력을 확인한다.

```bash
ros2 topic echo /tob/boo/pose --once
ros2 topic echo /tob/pumpkin/pose --once
ros2 topic echo /tob/perception/pumpkin_detection --once
```

입력이 없는 명령은 기다리므로 각 노드의 발행을 먼저 확인한다.

### 8.2 직접 실행

현재 Localizer의 ros2 run 진입점과 전용 YAML은 등록 전이므로, 소스의 Python 모듈을 별도 터미널에서 실행한다.

```bash
cd ~/Trick_or_Bot
PYTHONPATH="$PWD/ros2_ws/src/tob_localization:$PYTHONPATH" \
python3 -m tob_localization.target_localizer_node
```

소스 경로를 기존 PYTHONPATH에 추가하는 방식이며 ROS와 빌드된 tob_interfaces의 Python 경로는 유지한다.

| 파라미터 | 코드 초기값 |
|---|---|
| map_frame | map |
| pose_buffer_duration_s | 5.0초 |
| pose_buffer_max_samples | 로봇별 100개 |
| detection_timeout_s | 1.0초 |
| pose_timeout_s | 1.0초 |
| max_detection_pose_delta_s | 0.5초 |
| max_pose_pair_delta_s | 0.3초 |
| future_tolerance_s | 0.1초 |

초기값은 여유를 둔 기능 확인용이며 실장비 판정 기준으로 보정된 값이 아니다. 실행 시 필요한 파라미터를 지정할 수 있다.

```bash
PYTHONPATH="$PWD/ros2_ws/src/tob_localization:$PYTHONPATH" \
python3 -m tob_localization.target_localizer_node --ros-args \
  -p max_detection_pose_delta_s:=0.5 \
  -p max_pose_pair_delta_s:=0.3
```

### 8.3 결과와 실패 상황 확인

별도 터미널에서 관측을 확인한다.

```bash
ros2 topic echo /tob/target/observation
```

갱신율은 다른 터미널에서 측정한다.

```bash
ros2 topic hz /tob/target/observation
```

| 상황 | 기대 결과 |
|---|---|
| Pumpkin이 보이고 두 위치가 유효 | detected=true, map_valid=true, 위치·거리 포함 |
| Pumpkin이 화면에서 사라짐 | detected=false, map_valid=false, 위치·거리 기본값 |
| 한쪽 위치 노드를 중단 | 잔여 위치 만료 후 detected=true, map_valid=false |
| Detector 또는 카메라 입력 중단 | 새 최종 관측 발행 중단 |
| 위치만 계속 갱신 | 새로운 탐지가 없으면 관측 발행 없음 |
| 오래된 탐지가 도착 | 해당 관측 발행 생략 |

탐지됐지만 위치가 무효인 결과는 신뢰도·박스를 유지하고 위치·거리만 무효로 처리한다. map_valid=false일 때 거리 기본값 0을 실제 근접 거리로 사용하지 않는다.

### 8.4 거리 및 시각 검증

- 먼저 두 로봇을 정지시킨 상태로 확인하고 이후 천천히 이동하며 거리 변화를 확인한다.
- distance_m은 사용한 두 위치의 hypot(dx, dy)와 일치해야 한다. 물리적 비교는 표면 간격이 아닌 합의된 로봇 기준점 사이 거리로 한다.
- 최종 header는 원본 영상 촬영 시각·카메라 frame_id를 유지한다.
- target_position.header는 선택된 Pumpkin 위치 샘플 시각·map 프레임을 기록한다.
- 위치 샘플은 촬영 시각에 가장 가까운 것을 선택하고 동률이면 촬영 이전 샘플을 우선한다. 최신 pose echo와 항상 같은 샘플이라는 뜻은 아니다.
- 위치·탐지의 만료, 촬영과 각 위치의 시각 차이 및 두 위치 사이 차이를 모두 검사한다. map_valid=false가 지속되면 입력 프레임·시각·갱신 상태를 확인한다.
- frame_id가 같다는 이유만으로 두 지도의 실제 좌표 정렬이 확인된 것은 아니다.

## 9. 문제 확인표

| 증상 | 확인할 항목 |
|---|---|
| turtlebot4_navigation 패키지를 못 찾음 | turtlebot4_ws/install/setup.bash 적용 여부 |
| 노드 실행 파일을 못 찾음 | 최신 소스 빌드, 프로젝트 install/setup.bash 적용 여부 |
| model_path/pose_topic 비어 있음 | params-file 전달 및 YAML 노드 이름·namespace 매칭 |
| 설정 또는 모델 파일 없음 | 패키지 재빌드, 설치 share 경로 확인 |
| TF map 프레임 없음 | AMCL·지도 서버 활성화, 초기 위치, scan 및 remapping |
| 위치 출력 없음 | TF 체인, 1초 유효시간, 시계 동기화, 미래 시각, 반복 TF 시각 |
| 탐지 출력 없음 | 카메라 입력, QoS, GPU·모델 상태, 처리 오류 로그 |
| 다른 PC/로봇 토픽이 안 보임 | ROS_DOMAIN_ID 및 네트워크 discovery 설정 |
| 위치가 서로 다른 지도 기준 | 지도 origin·방향·좌표 기준 정렬; frame_id만 비교하지 않음 |
| Localizer를 ros2 run으로 실행할 수 없음 | 현재는 8절의 Python 모듈 직접 실행 사용; 진입점 등록은 5단계 예정 |
| 최종 관측이 계속 map_valid=false | 두 위치 수신, 지도 frame_id, 원본·수신 만료 및 샘플 시각 차이 |
| Localizer 출력 자체가 없음 | 탐지 입력 중단·만료·미래 시각·중복 시각, ROS 환경 및 도메인 |

현재 기준에서 각 노드는 Ctrl+C로 종료한다. 테스트를 다시 시작할 때 이전 동일 노드 프로세스가 남아 있지 않은지 확인한다.

## 10. 검증 범위와 다음 작업

구현 과정에서 확인한 내용:

- Detector의 실제 GPU 추론 및 오류 처리, 사용자 실장비 탐지 결과 수신.
- RobotPoseNode 테스트 5개: 실제 ROS TF 분리·결합·시각 보존, 중복·누락·만료 및 무효 결과 거부.
- Boo bag의 TF를 메모리에서 읽은 약 110.8초 검증: 1,095개 위치, 평균 약 9.89Hz, 만료 후 발행 중단.
- RobotPoseNode 패키지 빌드·YAML 설치·실행 진입점 및 새 코드 스타일 검사.
- Localizer 15개와 RobotPoseNode 5개, 총 20개 기능 테스트 통과. 정상 거리·시각 보존, 미탐지 초기화, 누락·만료·미래·좌표·시각 오류, 버퍼 상한·수신 만료·시계 초기화와 실제 ROS 메시지 전달을 포함한다.

기능 테스트 재실행 방법:

```bash
cd ~/Trick_or_Bot
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
ROS_DOMAIN_ID=73 ROS_LOG_DIR=/tmp/tob-localizer-tests \
PYTHONPATH="$PWD/ros2_ws/src/tob_localization:$PYTHONPATH" \
python3 -m pytest -q -p no:cacheprovider \
  ros2_ws/src/tob_localization/test/test_target_localizer_node.py \
  ros2_ws/src/tob_localization/test/test_robot_pose_node.py
```

사용 중인 실장비 도메인과 분리된 73에서 합성 데이터를 사용한다. 설치된 pytest와 launch_testing의 호환성 오류를 피하기 위해 자동 플러그인 로딩을 끈다. 이 테스트는 실제 ROS 통신을 포함하지만 실물 로봇의 거리 정확도나 네트워크 지연을 검증하지 않는다.

Bag 검증 결과가 두 로봇 실장비의 장기 안정성이나 거리 정확도를 보장하는 것은 아니다. Pumpkin TF·공통 지도와 디버그 연속 갱신은 실제 실행 환경에서 확인한다.

다음 5단계는 Localizer의 전용 YAML·실행 진입점·패키징을 연결하는 작업이다. 이후 두 로봇 실물 환경에서 거리 오차·지연 및 실패 상황을 검증한다. 자세한 통신 계약은 [interfaces.md](interfaces.md), 개발 계획은 [DESIGN_TEMP.md](../ros2_ws/src/tob_perception/DESIGN_TEMP.md)를 참고한다.
