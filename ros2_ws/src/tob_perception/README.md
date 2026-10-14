# tob_perception

부우 OAK-D RGB 영상과 USB 웹캠에서 펌킨을 탐지하는 ROS 2 Python 패키지다.

| 파일 | 역할 |
|---|---|
| `tob_perception/detector.py` | 공통 YOLO 모델 로딩·GPU 추론 |
| `tob_perception/boo_detector_node.py` | 부우 압축 영상 구독·탐지 발행 |
| `tob_perception/webcam_detector_node.py` | USB 웹캠 직접 캡처·탐지 발행 |
| `config/detectors.yaml` | 모델·카메라·토픽·처리 주기 설정 |
| `models/` | `boo.pt`(부우), `web_cam.pt`(웹캠), `past/`(비교용 과거 모델) |
| `test/` | 기능·설치·ROS 통신·실물 GPU/웹캠 테스트 |

## 환경과 빌드

필수 환경은 Linux/V4L2, ROS 2 Jazzy, colcon, CUDA를 사용할 수 있는 PyTorch,
Ultralytics, NumPy, OpenCV다. 테스트에는 pytest와 PyYAML도 필요하다.
ROS 의존성은 `package.xml`, Python 의존성은 `setup.py`를 기준으로 준비한다.
사용하는 Python 환경에서 ROS 모듈과 위 라이브러리를 함께 import할 수 있어야 한다.

아래 명령은 저장소 루트에서 시작한다. 배포는 일반 빌드, 개발은 `--symlink-install`을 추가한다.

```bash
source /opt/ros/jazzy/setup.bash
cd ros2_ws
colcon build --packages-up-to tob_perception
source install/setup.bash
cd ..
python3 -c 'import torch; print("CUDA:", torch.cuda.is_available(), "GPUs:", torch.cuda.device_count())'
```

새 터미널마다 ROS와 `ros2_ws/install/setup.bash`를 source한다.
로봇과 같은 `ROS_DOMAIN_ID` 및 discovery 설정을 사용하고 PC·로봇 시계를 동기화한다.
모델·설정을 수정하면 다시 빌드한다. `models/*.pt`만 설치되며 `models/past/`는 설치되지 않는다.

## 배포 실행

부우 카메라 드라이버가 `/robot1/oakd/rgb/image_raw/compressed`를 발행해야 한다.

```bash
ros2 run tob_perception boo_detector_node --ros-args \
  --params-file "$(ros2 pkg prefix --share tob_perception)/config/detectors.yaml"
```

웹캠은 장치·해상도·클래스·처리 주기를 실제 장비에 맞춰 `detectors.yaml`에 설정한다.
현재 설정은 webcam1=`/dev/video2`, webcam2=`/dev/video4`, 모두 640×480이다.
각 카메라는 별도 프로세스로 실행한다.

```bash
ros2 run tob_perception webcam_detector_node --ros-args \
  -r __ns:=/tob/webcam2 \
  --params-file "$(ros2 pkg prefix --share tob_perception)/config/detectors.yaml"
```

webcam1은 namespace를 `/tob/webcam1`로 바꾼다. namespace·노드명은 YAML 키와 일치해야 한다.
장치 변경은 `-p camera_device:=/dev/videoX`처럼 전달할 수 있다.
박스가 표시된 JPEG가 필요하면 두 명령의 `--ros-args` 앞에 `--debug`를 추가한다.
종료는 Ctrl+C다.

| 입력/출력 | 토픽 |
|---|---|
| 부우 입력 | `/robot1/oakd/rgb/image_raw/compressed` |
| 부우 탐지 | `/tob/perception/pumpkin_detection` |
| 부우 디버그 | `/tob/perception/debug/image/compressed` |
| 웹캠 탐지 | `/tob/webcamN/perception/pumpkin_detection` |
| 웹캠 디버그 | `/tob/webcamN/debug/image/compressed` |

탐지는 `tob_interfaces/msg/TargetObservation`, 영상은 `sensor_msgs/msg/CompressedImage`다.
QoS는 `RELIABLE / VOLATILE / KEEP_LAST / depth=1`이며 부우 영상 발행자와 호환되어야 한다.

- `model_path` 상대 경로는 패키지 share 기준이다. 외부 모델은 절대 경로를 사용한다.
- `device`는 GPU 번호다. CUDA를 사용할 수 없으면 시작을 중단한다.
- `target_class_id`와 `confidence_threshold`로 후보를 걸러 최고 신뢰도 한 건을 선택한다.
- 탐지 header는 영상 시각·frame을 유지하고 bbox는 0~1 정규화 좌표다.
- 정상 미탐지는 `detected=false`와 신뢰도·bbox 0으로 발행한다. 처리 실패는 발행하지 않는다.
- 탐지 단계의 `map_valid=false`이며 위치·거리는 [tob_localization](../tob_localization/README.md)이 처리한다.
- 웹캠은 `use_sim_time=false`가 필요하다. 장치 읽기·해상도 오류는 캡처를 중단하고 실패 종료한다.

## 개발 테스트

빌드 환경을 source한 뒤 저장소 루트에서 실행한다. 기능 테스트는 GPU·USB를 모킹하지만
실제 라이브러리와 ROS 메시지·DDS를 사용한다. 설치 테스트는 임시 경로에서 colcon 빌드를 수행한다.
73은 개발용 domain 예시이며 실장비에서 사용하지 않는 값을 선택한다.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
ROS_DOMAIN_ID=73 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOG_DIR=/tmp/tob-perception-tests \
python3 -m pytest -q -p no:cacheprovider \
  ros2_ws/src/tob_perception/test/test_detector.py \
  ros2_ws/src/tob_perception/test/test_boo_detector_node.py \
  ros2_ws/src/tob_perception/test/test_webcam_detector_node.py \
  ros2_ws/src/tob_perception/test/test_package_config.py
```

실제 GPU·부우 모델 검증은 독립적으로 라벨링한 양성·음성 이미지가 필요하다.
`cases.json`은 `[{"image":"present.jpg","boxes":[[20,30,80,90]]},{"image":"absent.jpg","boxes":[]}]`
형식이며 이미지 경로는 JSON 기준, 박스는 원본 픽셀 xyxy다. 좌표 예시는 실제 정답으로 교체한다.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider \
  ros2_ws/src/tob_perception/test/test_detector_gpu.py \
  --run-gpu --gpu-cases /absolute/path/cases.json
```

실물 USB/CUDA 처리율 측정은 선택한 웹캠을 사용하는 노드를 종료한 뒤 실행한다.
이 테스트는 소스 `config/detectors.yaml`을 읽는다.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider \
  ros2_ws/src/tob_perception/test/test_webcam_performance.py \
  --run-webcam --webcam-camera webcam2 --webcam-seconds 30 \
  --webcam-output /tmp/tob-webcam-performance
```

CSV·JSON의 처리율·지연은 탐지 정확도나 ROS/JPEG 출력 성능을 뜻하지 않는다.
`--webcam-min-fps` 기본값 0은 처리율 합격 기준을 적용하지 않는다.

실행 확인은 아래 명령을 각각 실행한다. 영상은 `rqt_image_view`의 compressed transport로 확인한다.

```bash
ros2 topic echo /tob/perception/pumpkin_detection --once
ros2 topic echo /tob/webcam2/perception/pumpkin_detection --once
ros2 topic hz /tob/webcam2/debug/image/compressed
```

출력이 없으면 입력 영상의 QoS, GPU·모델, YAML namespace, 장치 경로와 오류 로그를 확인한다.
공통 메시지 계약은 [interfaces.md](../../../docs/interfaces.md)를 따른다.
