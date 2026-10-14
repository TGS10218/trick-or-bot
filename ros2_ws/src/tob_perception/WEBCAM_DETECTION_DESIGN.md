# 웹캠 탐지 및 디버그 영상 발행 설계

- 작성일: 2026-10-12
- 입력 설계 변경일: 2026-10-12
- 상태: USB 탐지·디버그 구현·자동 검증 및 USB+Detector 성능 실측 완료. 실제 ROS/JPEG 포함 통합 성능은 미검증.
- 사용자 확정 사항: AMR과 같은 탐지/위치 계산 분리, 웹캠 2대의 namespace 지원, USB 웹캠을 OpenCV로 직접 읽기.
- 배포 전제 확정(2026-10-13): 웹캠마다 같은 네트워크 대역의 서로 다른 PC에서 실행한다. 같은 PC의 두 카메라 동시 운용 검증은 요구하지 않으며, 탐지 단계는 현재 구조 검증을 기준으로 마무리한다. ROS/JPEG 통합 성능 미검증 상태를 실측 완료로 바꾸지는 않는다.
- 현재 범위: 장치 열기 → 이미지 프레임 획득 → 탐지 → 탐지 메시지·디버그 영상 발행.
- 구현 범위: webcam_detector_node.py, detectors.yaml, 메시지 의존성 및 테스트. 공유 Detector에 비정상 confidence·bbox 거부 검사 추가.

## 1. 목적과 기준

USB 웹캠을 webcam_detector_node가 직접 소유하고 cv2.VideoCapture로 영상을 가져온다. 입력은 ROS 메시지가 아닌 메모리의 이미지 배열이다. ROS는 탐지·디버그 출력에 사용한다.

AMR과 동일하게 detector.py를 재사용하고 탐지 노드와 후속 위치 계산 노드를 분리한다. AMR과 같은 것은 탐지 처리·출력 구조이며, 영상 입력 방식과 header 생성 주체는 다르다.

이번 범위에 homography, 대표 바닥 픽셀 선택, 보정 파일 생성, 지도 좌표·거리 계산, 최종 관측 발행, game_manager와 Boo 제어 내부 처리는 포함하지 않는다.

| 기준 파일 | 검토 목적 |
|---|---|
| [interfaces.md](../../../docs/interfaces.md) | 탐지/위치 계산 책임, 시각·무효 관측·QoS 규칙. 기존 Level 1의 외부 웹캠 제외 범위는 이번 확장과 구분 |
| [TargetObservation.msg](../tob_interfaces/msg/TargetObservation.msg) | 실제 필드·타입. 이번 단계에서 메시지 변경 없음 |
| [webcam_detector_node.py](tob_perception/webcam_detector_node.py) | USB 캡처·탐지·디버그·장애 종료 구현. 실장비 검증은 별도 |
| [detector.py](tob_perception/detector.py) | GPU 모델 로딩과 BGR 배열 추론 재사용 |
| [boo_detector_node.py](tob_perception/boo_detector_node.py) | 후보 선택·bbox 정규화·선택적 JPEG 디버그 발행 기준 |
| [detectors.yaml](config/detectors.yaml) | 후속 웹캠별 실행 설정 |
| [모델 문서](models/README.md) | web_cam.pt 설명. 실제 클래스 ID·성능은 추가 확인 |
| [setup.py](setup.py), [package.xml](package.xml) | 실행 진입점·설정 설치·의존성 |
| [DESIGN_TEMP.md](DESIGN_TEMP.md) | 기존 AMR 탐지 및 위치 결합 설계 |

## 2. 연결과 namespace

~~~text
USB 웹캠 1 → 운영체제 카메라 장치 → VideoCapture.read()
    ↓ ret: bool, frame: NumPy BGR 배열
/tob/webcam1/webcam_detector_node
    ├─ TargetObservation → /tob/webcam1/perception/pumpkin_detection
    └─ CompressedImage   → /tob/webcam1/debug/image/compressed (--debug)

USB 웹캠 2 → 별도 카메라 장치 → 별도 VideoCapture.read()
    ↓ ret: bool, frame: NumPy BGR 배열
/tob/webcam2/webcam_detector_node
    ├─ TargetObservation → /tob/webcam2/perception/pumpkin_detection
    └─ CompressedImage   → /tob/webcam2/debug/image/compressed (--debug)
~~~

| 항목 | 규칙 |
|---|---|
| 노드 이름 | webcam_detector_node; 카메라별 별도 프로세스 |
| namespace | /tob/webcam1, /tob/webcam2 제안. launch 또는 __ns remapping |
| 영상 입력 | camera_device에 명시한 USB 카메라를 직접 열기. 영상 subscription 없음 |
| detection_topic | 상대 이름 perception/pumpkin_detection |
| debug_image_topic | 상대 이름 debug/image/compressed |
| source | 카메라별 명시적 출처. webcam1, webcam2 제안 |
| camera_frame_id | 카메라별 명시적 프레임 ID. namespace와 별도 설정 |

Namespace는 출력 통신 경로만 바꾼다. USB 장치 선택, source, camera_frame_id는 각각 지정해야 한다. 한 VideoCapture와 한 Detector를 각 프로세스가 소유한다. 같은 USB 장치를 두 노드가 열지 않도록 배포 설정에서 검사한다.

camera_device는 명시적인 로컬 장치 경로 문자열로 제한한다. 예: /dev/video0 또는 확인된 /dev/v4l/by-id/... 경로. URL·영상 파일·자동 장치 검색은 지원 범위에 넣지 않는다. 장치 번호가 재연결 시 달라질 수 있으므로 고정 경로 사용 가능 여부를 실장비에서 확인한다.

GPU 번호 device와 USB 장치 camera_device는 서로 다른 설정이다.

## 3. 세부 I/O 계약

### 3.1 직접 캡처 입력

| 데이터 | 계약 |
|---|---|
| 입력 출처 | USB 카메라 → OS 드라이버 → OpenCV VideoCapture |
| 호출 | ret, frame = capture.read() |
| ret | 읽기 성공 여부. false이면 정상 미탐지와 구분 |
| frame | 원본 크기의 H×W×3, uint8 NumPy 배열, BGR 채널 순서 |
| 실제 해상도 | frame.shape에서 확인. 설정 image_width/image_height와 일치 |
| header | 입력 배열에는 없음. 성공적인 read 반환 직후 노드가 생성 |
| stamp | read 반환 직후 확보한 ROS 시각을 획득 시각으로 기록 |
| frame_id | 시작 시 설정한 camera_frame_id |
| source | 시작 시 설정한 카메라별 관측 출처 |

사용자가 표현한 RGB 영상은 컬러 프레임을 의미한다. 기존 Detector의 계약에 맞춰 OpenCV의 BGR 배열을 그대로 전달한다. 별도 BGR→RGB→BGR 변환을 넣지 않는다. 선택 백엔드의 실제 출력이 BGR 3채널인지 시작 검증에서 확인한다.

read()에는 입력 ROS header가 없으며 일반적인 USB VideoCapture 경로가 실제 센서 노출 시각을 제공한다고 가정하지 않는다. stamp는 **노드가 프레임을 얻은 시각의 근사값**이다. 추론 완료나 발행 시각으로 다시 덮어쓰지 않는다.

획득 시각 기반 만료 검사는 read 반환 이후 처리 지연을 검사한다. 카메라·드라이버 버퍼에 오래 머문 프레임은 이 검사만으로 찾아낼 수 없다. 이 한계는 후속 Boo 위치 시각 연결과 실장비 지연 검증에 전달한다.

노드가 원본 frame을 crop·resize·flip·왜곡 보정하지 않는다. 모델 내부 resize는 기존 Detector가 처리하며 반환 bbox는 원본 영상 좌표를 사용한다.

### 3.2 탐지 출력

| 필드 | 탐지 성공 | 정상 미탐지 |
|---|---|---|
| header | 해당 read의 획득 시각·camera_frame_id | 동일 |
| source | 해당 카메라 설정 | 동일 |
| detected | true | false |
| confidence | 선택 후보의 신뢰도 | 0 |
| bbox_center_x/y | 원본 영상 정규화 중심 | 0 |
| bbox_width/height | 원본 영상 정규화 크기 | 0 |
| map_valid | false | false |
| target_position | 새 메시지 기본값, 무효 | 동일 |
| distance_m | 0, 무효 | 동일 |

정상 처리한 프레임당 새 TargetObservation 1개를 생성·발행한다. 미탐지도 발행한다. 장치 읽기 실패·배열 오류·추론 오류·만료는 미탐지로 위장하지 않고 발행을 생략한다.

target_position의 header는 시각 0·frame_id 빈 문자열, point는 x/y/z=0이다. 무효 위치·거리 기본값을 실제 원점이나 근접 거리로 사용하지 않는다.

### 3.3 디버그 출력

| 항목 | 계약 |
|---|---|
| 타입 | sensor_msgs/msg/CompressedImage |
| header | 해당 탐지 메시지와 같은 획득 header |
| format | bgr8; jpeg compressed bgr8 |
| data | 같은 BGR 프레임에 선택 bbox·클래스명·신뢰도를 표시한 JPEG 바이트 |
| 크기 | 입력 frame 크기 유지 |
| 미탐지 | bbox 없는 현재 프레임도 발행 |
| 활성화 | --debug 지정 시 publisher 생성·그리기·인코딩 |
| 실패 | 디버그 경로만 종료. 이미 발행한 탐지 결과 유지 |

탐지와 디버그는 같은 header로 대응하지만 별도 토픽이다. 원자적 전달·도착 순서·두 메시지 동시 수신은 보장하지 않는다.

## 4. 설정과 시작 단계

### 4.1 파라미터

설정은 시작 시 읽고 read-only로 유지한다. 변경은 노드 재실행으로 적용한다.

| 파라미터 | 제안 및 검사 |
|---|---|
| camera_device | 필수 비어 있지 않은 로컬 카메라 장치 경로. 카메라별 별도 지정 |
| camera_frame_id | 필수 비어 있지 않은 카메라 프레임 문자열 |
| image_width, image_height | 필수 양의 정수. 보정에 사용할 실제 캡처 크기 |
| camera_fps | 제안 기본 0: 장치 기본 FPS 사용. 양수: 해당 FPS 요청. 음수·비유한 값 거부 |
| capture_rate_hz | 필수 양의 유한값. 프레임 읽기·처리 타이머의 목표 호출 주기 |
| image_timeout_s | 필수 양의 유한값. 획득 후 처리 지연 허용값; 실측 후 지정 |
| model_path | 필수 기존 .pt 파일. 제안 models/web_cam.pt |
| device | 기본 0; 0 이상의 GPU 인덱스, CUDA 사용 가능 검사 |
| target_class_id | 필수 0 이상의 정수. 웹캠 모델 실제 클래스 확인 |
| confidence_threshold | 제안 초기값 0.5, 유한한 0~1 값. 검증 완료 기준값이 아님 |
| detection_topic | 기본 상대 이름 perception/pumpkin_detection |
| debug_image_topic | 기본 상대 이름 debug/image/compressed |
| source | 필수 카메라별 출처. 중복 여부는 배포 구성에서 확인 |
| use_sim_time | USB 실장비 직접 캡처는 false. true는 이번 실행 범위에서 시작 거부 |

image_topic, expected_frame_id, 입력 format 검사, 영상 입력 QoS, future_tolerance_s는 USB 입력 설계에 사용하지 않는다. camera_frame_id로 header를 직접 만들며 외부 입력 timestamp와 비교하지 않는다.

상대 모델 경로는 tob_perception share 기준으로 해석한다. 검증되지 않은 해상도·FPS·처리 주기·만료값을 실장비 기본값으로 기입하지 않는다.

### 4.2 시작 데이터 흐름

| 단계 | 입력 출처 | 처리 | 출력/예외 |
|---|---|---|---|
| S00 | CLI·ROS 인자 | --debug 분리, ROS 초기화, 노드 namespace 적용 | 노드 실행 문맥. 인자 오류 시 시작 실패 |
| S01 | ROS 파라미터/YAML | 타입·필수값·토픽명·장치 경로·use_sim_time 검증 | 실행 설정. 오류 시 시작 실패 |
| S02 | model_path·GPU·클래스 | Detector 생성, 모델 1회 로딩, 클래스명 확보 | Detector. GPU·모델 오류 시 시작 실패 |
| S03 | camera_device | Linux ROS 환경 제안 백엔드 CAP_V4L2로 VideoCapture 생성, isOpened 확인 | capture 객체. 열기 실패 시 원인 기록·자원 정리 |
| S04 | image_width/height, camera_fps | 폭·높이 set, FPS는 양수일 때 요청. 버퍼 크기 1 요청 가능 여부 확인 | 요청 결과 및 get 반환값 기록. 속성 설정만으로 성공 판정하지 않음 |
| S05 | capture | 첫 read, 실제 배열 타입·채널·해상도 검사 | 확인된 캡처 조건. 실패·해상도 불일치 시 시작 실패 |
| S06 | 출력 토픽·debug 옵션 | 탐지 publisher, 선택적 디버그 publisher 생성 | 출력 핸들. 생성 오류 시 정리 |
| S07 | capture_rate_hz | 주기 1/rate의 ROS 타이머 생성, 단일 executor로 spin | 프레임 처리 루프 시작 |

S05의 검증 프레임은 출력하지 않고 버린다. 시작 완료 후 타이머의 첫 read부터 정식 관측으로 처리한다. 시작 로그에 namespace, 실제 장치·백엔드, source/frame ID, 요청·확인 해상도/FPS, 모델/GPU와 해석된 출력 토픽을 기록한다.

첫 프레임의 실제 해상도가 요구 크기와 다르면 자동 resize로 맞추지 않는다. set() 결과와 get() 값은 참고이며 실제 frame.shape가 최종 기준이다. FPS·버퍼 설정 지원 실패는 경고와 실측 항목으로 남긴다. 해상도·BGR 배열 계약을 충족하지 못하면 시작을 중단한다.

OpenCV 속성 지원은 장치·드라이버·백엔드에 따라 달라진다. set() 성공도 실제 요청값 적용을 보장하지 않으므로 프레임과 실측으로 확인한다. [OpenCV VideoCapture 공식 문서](https://docs.opencv.org/4.x/d8/dfe/classcv_1_1VideoCapture.html)

## 5. 프레임별 처리 흐름

함수 이름은 후속 구현용 제안이다. 지역 데이터는 함수 인자·변수이며 새 ROS 메시지 타입이나 중간 클래스 추가를 의미하지 않는다.

~~~text
F00 타이머 실행 → 이번 읽기 시작 ROS/monotonic 시각
F01 capture.read() → ret + frame
    ├─ 읽기 실패/빈 frame → 출력 없음, 캡처 장애 종료
F02 성공 read 직후 획득 시각·camera_frame_id로 header 생성
    ├─ 읽기 구간 시계 역행/장시간 읽기 → 이번 프레임 폐기
F03 원본 BGR 배열·해상도 검사
    ├─ 배열 오류 → 이번 프레임 출력 없음
    ├─ 해상도 불일치 → 출력 없음, 캡처 조건 장애 종료
F04 Detector.detect(frame) → list[Detection]
    ├─ 추론 오류 → 이번 프레임 출력 없음
F05 최고 confidence 후보 선택·검증 → Detection 또는 None
    ├─ [] → 정상 미탐지
    ├─ 비정상 후보 → 이번 프레임 출력 없음
F06 bbox clip·정규화 → 새 TargetObservation
F07 획득 이후 만료·시계 검사 → 탐지 publish
    ├─ 오류/만료 → 출력 생략
    ├─ debug 꺼짐 → 처리 종료
F08 frame.copy() → 같은 관측의 bbox·라벨 그리기
F09 JPEG 인코딩 → 새 CompressedImage
F10 디버그 발행 직전 만료 검사 → debug publish
F11 지역 프레임 데이터 정리 → 다음 타이머/종료 대기
~~~

### F00. 처리 호출은 어디서 들어오는가

| 항목 | 데이터와 처리 |
|---|---|
| 출처/통로 | 노드 시작 시 만든 ROS 타이머 → _capture_callback() |
| 입력 | 인자 없음. 지속 상태 capture·Detector·설정·publisher 사용 |
| 주기 | 1/capture_rate_hz 목표 주기. USB 카메라 FPS와 별개 |
| 지역 데이터 | read_start_ros_ns, read_start_monotonic_ns |
| 처리 | 종료/장애 상태이면 새 read를 시작하지 않음. 정상 상태이면 현재 시각 확보 |
| 다음 연결 | F01. 영상 subscription callback은 만들지 않음 |

한 타이머 callback에서 read부터 탐지·디버그까지 순차 처리한다. 단일 executor를 사용하고 동시 read·추론용 스레드·누적 작업 큐는 추가하지 않는다. 실제 실행 주기는 read·추론·JPEG 소요 시간과 스케줄링에 따라 목표보다 낮아질 수 있다.

### F01. USB 장치에서 프레임 읽기

| 항목 | 데이터와 처리 |
|---|---|
| 입력 출처 | S03에서 연 capture 객체가 참조하는 USB 장치 |
| 호출 | ret, frame = capture.read() |
| 정상 반환 | ret=true, 비어 있지 않은 frame ndarray |
| 시각 확보 | read 반환 직후 ROS 시각 acquired_ros_ns와 monotonic 시각 acquired_monotonic_ns 기록 |
| 실패 조건 | read 예외, ret=false, frame=None, frame.size=0, capture가 닫힘 |
| 실패 로직 | 이번 관측 발행 없음 → 장애 플래그 → 타이머 cancel → 실행 루프 종료 → capture.release 및 실패 종료 |
| 다음 연결 | 정상 frame과 획득 시각 → F02 |

읽기 실패는 정상 미탐지가 아니다. 자동 재연결·다른 USB 장치 fallback·같은 프레임 재발행은 하지 않는다. 사용자 재실행 전에 장치 연결·접근 권한·다른 프로세스 점유를 확인할 수 있도록 장치 경로와 원인을 로그에 남긴다.

일시적 read 실패도 초기 설계에서는 실패 종료한다. 재시도 횟수·자동 복구를 추가하려면 별도 요구와 실패 기준을 먼저 정한다.

### F02. 획득 header 생성과 읽기 구간 검사

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | frame, 읽기 시작/반환 ROS·monotonic 시각, camera_frame_id |
| 시각 검사 | acquired_ros_ns>0, 읽기 구간 및 직전 시각 대비 ROS 시각 역행 없음 |
| 읽기 소요 시간 | read_elapsed_s=(acquired_monotonic_ns-read_start_monotonic_ns)/1e9 |
| 장시간 읽기 | read가 반환했지만 read_elapsed_s>image_timeout_s이면 해당 프레임 생략 |
| header 생성 | 새 Header, stamp=획득 ROS 시각, frame_id=camera_frame_id |
| 다음 연결 | frame + acquired_header + acquired_monotonic_ns → F03 |
| 실패 분기 | 시각 역행·비양수 시각·장시간 read이면 DEBUG 원인 기록, 현재 프레임 return. 다음 타이머에서 새 read |

획득 시각은 이후 한 번도 새 현재 시각으로 덮어쓰지 않는다. 입력 header deep copy나 외부 stamp의 중복·역순 검사는 없어졌다.

같은 화면의 연속 프레임은 정상일 수 있다. 픽셀 배열이 같다는 이유로 중복 프레임으로 제거하지 않는다. read 결과에 하드웨어 frame 번호가 없으므로 fresh 센서 프레임인지 완전히 검증할 수 없다. 같은 clock stamp가 생기면 해당 획득을 생략하고 다음 read를 기다리며, stamp를 인위적으로 증가시키지 않는다. 시계 역행 시 마지막 획득 시각 기록을 초기화한다.

OpenCV의 일반 read 호출이 V4L2에서 지정 시간 내에 반드시 반환한다고 보장하지 않는다. read_elapsed 검사도 반환 이후에만 가능하다. 이번 단일 흐름의 장애·종료 응답성을 실제 USB 분리·읽기 지연 상황에서 검증하고, 문제가 확인되면 캡처 실행 구조를 재검토한다.

### F03. BGR 배열과 실제 해상도 검사

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | USB read가 반환한 frame |
| 검사 | ndarray, dtype=uint8, ndim=3, channels=3, H>0,W>0 |
| 해상도 | H,W=frame.shape[:2]; W==image_width, H==image_height |
| 정상 출력 | 원본 frame, W,H, 획득 header → F04 |
| 배열 오류 | 오류 로그, 현재 프레임 발행 생략, 다음 read 대기 |
| 해상도 오류 | 보정 기준 위반으로 캡처 장애 종료. 다른 크기로 자동 resize하지 않음 |

USB 전송 포맷의 디코딩·색상 변환은 VideoCapture 백엔드가 처리한다. detector에 np.frombuffer/cv2.imdecode 입력 경로를 만들지 않는다. 노드는 최종 BGR 배열 계약을 검사한다.

### F04. 공유 Detector 추론

| 항목 | 데이터와 처리 |
|---|---|
| 입력 출처 | F03의 원본 BGR frame + 시작 시 로딩한 Detector |
| 통로 | _detector.detect(frame) Python 호출 |
| 내부 순서 | 이미지 검사 → YOLO.predict → 결과 구조 검사 → boxes.cpu → 원본 xyxy/class/confidence 추출 → 클래스·신뢰도 필터 |
| 설정 | GPU, target_class_id, confidence_threshold. save/show/stream 비활성 |
| 정상 출력 | list[Detection]. 정상 대상 없음은 [] |
| 예외 | 기존 Detector가 전달한 추론·결과 구조·비유한 값 오류 → 로그 → 현재 프레임 종료 |
| 다음 연결 | 후보 리스트와 원본 frame/header/W/H → F05 |

~~~python
[
    Detection(bbox=(x1, y1, x2, y2),
              class_id=target_class_id, confidence=0.91)
]
~~~

0.91은 설명용 값이다. 예외를 []로 바꾸지 않으며 이 단계에서 모델을 다시 로딩하지 않는다.

### F05. 후보 선택과 검증

| 입력/조건 | 처리 | 결과 |
|---|---|---|
| [] | 선택 생략 | selected=None, 정상 미탐지 → F06 |
| 후보 1개 이상 | confidence 최대값 선택, 동률이면 반환 목록 첫 후보 | selected=Detection |
| 선택 후보 | 클래스 일치, confidence 유한값·0~1·임계값 이상 검사 | 정상 후보 계속 |
| bbox | 네 좌표 유한값, x2>x1, y2>y1 | 정상 후보 → F06 |
| 비정상 결과 | 단계·source·획득 stamp·원인 기록 | 현재 프레임 종료; 다음 후보 fallback 없음 |

클래스·신뢰도를 통과한 정상 후보에 bbox 크기·화면 영역·미터 거리로 추가 탐지 조건을 넣지 않는다. 같은 클래스의 복수 객체에서 최고 신뢰도 선택만으로 실제 Pumpkin의 신원을 보장하지 않는다.

### F06. bbox 정규화와 탐지 메시지 생성

1. 새 TargetObservation 생성, 획득 header 복사, source 설정.
2. selected=None이면 detected=false, confidence·bbox=0 유지.
3. 선택 후보가 있으면 x를 [0,W], y를 [0,H]로 clip.
4. clip 후에도 x2>x1, y2>y1인지 검사. 실패하면 현재 프레임 종료.
5. 아래 식으로 원본 영상 기준 정규화.
6. detected=true, confidence와 정규화 bbox 대입.
7. map_valid=false, target_position·distance_m은 무효 기본값 유지.

~~~text
bbox_center_x = (x1+x2)/(2*W)
bbox_center_y = (y1+y2)/(2*H)
bbox_width    = (x2-x1)/W
bbox_height   = (y2-y1)/H
~~~

중심은 0~1, 너비·높이는 0 초과~1, 모든 값은 유한해야 한다. 비정상 계산을 정규화 값 재clip으로 숨기지 않는다. 계산·필드 대입 오류 시 현재 프레임의 두 출력을 생략한다.

~~~text
TargetObservation
  header: {stamp: 획득 시각, frame_id: 설정한 camera_frame_id}
  source: webcam1  # 예시
  detected: true/false
  confidence: float32
  bbox_center_x/y, bbox_width/height: float32
  map_valid: false
  target_position:
    header: {stamp: {sec: 0, nanosec: 0}, frame_id: ''}
    point: {x: 0.0, y: 0.0, z: 0.0}
  distance_m: 0.0  # 무효
~~~

### F07. 발행 전 만료 검사와 탐지 출력

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | observation, 획득 ROS/monotonic 시각 |
| 검사 | 현재 ROS 시각 역행 없음; 획득 이후 ROS 경과·monotonic 경과가 각각 0~image_timeout_s |
| 처리 | detection_publisher.publish(observation) 한 번 |
| 외부 통로 | /tob/webcam1/perception/pumpkin_detection → 후속 webcam_localizer_node |
| 내부 연결 | publish 호출 성공 및 debug 활성 시 F08. debug 비활성이면 F11 |
| 시간 실패 | DEBUG 원인 기록, 이번 프레임 출력 생략 |
| publish 예외 | ERROR 기록, 디버그 진행·재시도 없음 |

publish 호출 성공은 발행 계층에 넘겼다는 의미이며 구독자의 처리 완료를 보장하지 않는다. 호출 실패 시 일부 전달 여부를 단정하지 않고 같은 메시지를 재발행하지 않는다.

### F08. 같은 프레임의 bbox·라벨 그리기

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | 원본 frame + F07의 observation + 클래스명 |
| 처리 | frame.copy, 정규화 bbox에 W,H를 곱해 복원, round 후 x=[0,W-1], y=[0,H-1] 제한 |
| 표시 | 선택 bbox 1개 녹색 사각형, 클래스명·confidence 소수점 2자리 |
| 미탐지 | bbox 없이 현재 프레임 복사본 |
| 출력 | annotated: uint8 BGR[H,W,3] → F09 |
| 예외 | 복사·그리기 실패는 디버그 오류로 기록, 탐지 출력 유지 |

추론을 다시 하지 않는다. 정규화 연속 좌표와 정수 렌더링 좌표의 반올림 차이는 허용한다.

### F09. JPEG 및 디버그 메시지 생성

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | annotated, observation.header |
| 처리 | success,encoded=cv2.imencode('.jpg',annotated), success와 encoded.size>0 확인 |
| 메시지 | 새 CompressedImage, header 복사, format=bgr8; jpeg compressed bgr8, data=encoded.tobytes() |
| 출력 | debug_message → F10 |
| 예외 | 인코딩·바이트 변환·필드 대입 실패 시 디버그 경로 종료. 탐지 유지 |

입력은 BGR 배열이며 JPEG는 이 출력 단계에서 생성한다. 디버그가 꺼져 있으면 이 단계와 publisher를 만들지 않는다.

### F10. 디버그 발행과 연결

| 항목 | 데이터와 처리 |
|---|---|
| 입력 | debug_message, 같은 획득 ROS/monotonic 시각 |
| 검사 | F07과 같은 만료·시계 역행 검사 |
| 처리 | debug_publisher.publish(debug_message) 한 번 |
| 통로 | /tob/webcam1/debug/image/compressed → 영상 뷰어/디버그 구독자 |
| 실패 | 디버그만 생략/실패 처리. 탐지 철회·재추론·재발행 없음 |
| 다음 | F11 |

image_transport 뷰어에서는 /tob/webcam1/debug/image의 compressed transport를 선택한다. 일반 ROS 구독자는 정확한 compressed 토픽과 CompressedImage 타입을 사용한다.

### F11. 프레임 종료와 장치 수명

정상 처리·정상 미탐지·프레임 오류 종료 시 지역 frame/annotated/메시지를 다음 관측에 재사용하지 않고 해제한다. capture와 Detector는 프로세스 수명 동안 유지한다.

장치 장애·종료 요청 시 종료 상태 설정 → 타이머 cancel → 실행 루프 종료 → capture.release → node destroy → 활성 ROS shutdown 순서로 정리한다. 시작 중 일부 객체만 만들어진 경우에도 보유한 자원만 정리한다. read가 실행 중이면 반환 전까지 정리가 지연될 수 있다.

## 6. 예외 경계와 의사코드

| 경계 | 조건 | 처리 |
|---|---|---|
| 시작 | 필수 설정·GPU·모델·장치 열기·첫 프레임 실패 | ERROR, 자원 정리, 실패 종료 |
| 캡처 장애 | read 예외/false/빈 결과, 실제 해상도 변경 | ERROR, 두 출력 없음, 타이머 중단·실패 종료 |
| 프레임 오류 | 배열·추론·bbox·메시지 구성 오류 | ERROR, 해당 프레임 생략, 다음 read 계속 |
| 시간 생략 | 장시간 read 반환, 획득 후 만료, 시계 역행·동일 stamp | DEBUG, 해당 프레임 생략 |
| 디버그 | 렌더링·JPEG·디버그 publish 실패 | ERROR, 이미 발행한 탐지 유지 |
| 정상 종료 | Ctrl+C/ROS 외부 shutdown | 캡처·타이머·노드 정리, 정상 종료 |

장치 장애는 callback에서 장애 상태를 설정하고 상위 실행 루프가 실패 종료하도록 처리한다. 의도한 종료와 캡처 장애를 동일한 정상 종료 코드로 숨기지 않는다. 로그에 배열·영상 바이트 전체를 출력하지 않는다.

~~~python
def capture_callback():
    if stopping_or_capture_fault:
        return
    read_start_ros = clock.now()
    read_start_mono = monotonic_ns()
    try:
        ret, frame = capture.read()                 # F01
    except Exception as error:
        mark_capture_fault_and_cancel_timer(error)
        return
    acquired_ros = clock.now()
    acquired_mono = monotonic_ns()
    if not ret or frame is None or frame.size == 0:
        mark_capture_fault_and_cancel_timer('read failed')
        return
    header = make_acquisition_header_if_valid(      # F02
        read_start_ros, read_start_mono, acquired_ros, acquired_mono)
    if header is None:
        return
    try:
        width, height = validate_bgr_and_resolution(frame)  # F03
        candidates = detector.detect(frame)                # F04
        selected = select_and_validate(candidates)         # F05
        observation = build_observation(header, source, selected,
                                        width, height)     # F06
        if not acquisition_is_fresh(header, acquired_mono):
            return
        detection_publisher.publish(observation)           # F07
    except ResolutionMismatch as error:
        mark_capture_fault_and_cancel_timer(error)
        return
    except FrameProcessingError as error:
        log_frame_error(error)
        return
    if debug_publisher is None:
        return
    try:
        annotated = render_same_observation(frame, observation)  # F08
        debug_message = encode_debug_jpeg(annotated, observation.header)  # F09
        if acquisition_is_fresh(header, acquired_mono):
            debug_publisher.publish(debug_message)         # F10
    except DebugProcessingError as error:
        log_debug_error(error)
    # F11: 지역 데이터 해제, 다음 타이머 또는 종료 대기
~~~

의사코드의 예외 클래스와 helper 이름은 처리 경계 표기이다. 추가 클래스 계층을 요구하지 않으며 실제 구현에서는 기존 예외·검사 결과를 최소 코드로 처리한다.

## 7. QoS·주기·버퍼와 시각 한계

탐지·디버그 출력 QoS는 RELIABLE / VOLATILE / KEEP_LAST / depth=1이다. 입력은 USB 직접 캡처이므로 ROS 입력 QoS가 없다.

capture_rate_hz는 읽기·처리 타이머 호출 목표이고 camera_fps는 장치 캡처 FPS 요청이다. 둘 다 실제 탐지 발행 Hz를 보장하지 않는다. 타이머는 저장한 마지막 결과를 재발행하지 않고 매 호출마다 새 read를 시도한다.

OpenCV·OS·장치의 캡처 버퍼는 ROS 출력 depth와 별개이다. CAP_PROP_BUFFERSIZE=1은 지원 여부를 확인할 요청일 뿐 최신 프레임 보장이 아니다. [OpenCV 영상 I/O 속성](https://docs.opencv.org/4.x/d4/d15/group__videoio__flags__base.html)

초기 설계는 단일 read·추론 흐름으로 시작한다. 카메라 FPS가 처리율보다 높을 때 큐에 쌓인 과거 영상이 반환될 수 있으므로, 움직임과 외부 시간 기준으로 실제 영상 지연·누적 여부를 반드시 검증한다. 추론 시간만 보고 최신 프레임이라고 판단하지 않는다.

실장비 지연 요구를 충족하지 못하면 FPS·해상도 조정과 캡처 구조 변경을 별도 설계로 검토한다. 초기 설계에 임의 횟수의 grab 버리기, 정확한 노출 시각 추정, 최신 프레임 보장 주장을 넣지 않는다. 현재 image_timeout_s는 획득 후 처리 만료이며 센서 노출 후 전체 지연 상한이 아니다.

## 8. 흐름 예시

해상도·신뢰도는 설명용이며 실장비 설정값이 아니다.

| 사례 | 흐름 | 출력 |
|---|---|---|
| 정상 탐지 | read→BGR[480,640,3]→Detection((160,120,480,360),id,0.91)→정규화 중심/크기=(0.5,0.5,0.5,0.5)→관측→JPEG | 탐지 1개, debug 활성 시 영상 1개. 같은 획득 header |
| 정상 미탐지 | read→BGR→[]→selected=None→detected=false·bbox=0→현재 영상 JPEG | 미탐지 메시지 1개, debug 활성 시 영상 1개 |
| USB 읽기 실패 | read=false→캡처 장애→release | 두 출력 없음, 실패 종료 |
| 해상도 변경 | read 성공→요구 W,H 불일치→캡처 장애 | 두 출력 없음, 실패 종료 |
| bbox 오류 | 추론→최고 후보 x2<=x1→프레임 생략 | 두 출력 없음, 다음 read 계속 |
| 추론 중 만료 | 관측 구성→획득 후 경과>timeout | 두 출력 없음 |
| JPEG 오류 | 탐지 발행 성공→imencode 실패 | 탐지 1개만 발행 |

## 9. 단계별 구현·통합 계획

아래 단계의 코드·설정·자동 검증을 구현했다. USB 조건 실측과 실제 카메라 1대/2대 통합은 장비 설정 후 수행한다.

| 단계 | 작업 | 독립 완료 기준 |
|---|---|---|
| 1. USB 조건 확인 | 장치 경로·권한·백엔드·실제 해상도·지원 FPS 확인 | 각 카메라 read의 BGR 배열, 실제 크기와 장치 식별 확인 |
| 2. 설정/namespace | 카메라 장치·frame ID·source·상대 출력·모델 설정 | 두 namespace와 장치 분리, 잘못된 설정 시작 거부 |
| 3. 캡처 수명 | open·첫 read·타이머 read·장애·release | 정상 읽기, 장치 실패 출력 없음, 종료 시 장치 해제 |
| 4. 추론/관측 | Detector 재사용·최고 후보·정규화·초기화 | 정상/미탐지/오류의 필드·발행 규칙 일치 |
| 5. 디버그 | 동일 header·bbox·JPEG, --debug·실패 격리 | 원본 크기·미탐지 갱신·탐지 유지 |
| 6. 단일 카메라 통합 | 코드 진입점·YAML·USB→두 ROS 출력 | 실제 토픽 수신, USB 분리·장치 점유·종료 확인 |
| 7. PC 간 두 카메라 통합 | 서로 다른 PC에서 각각 VideoCapture/Detector, namespace별 실행 | 출처·토픽 교차 연결 없음, DDS 통신·시계 동기화·각 PC 처리율 및 네트워크 지연 검증 |
| 8. 후속 인계 | 해상도·채널·카메라 식별·시각 근사 및 지연 조건 | localizer/보정이 같은 영상 조건과 시각 의미 사용 |

예상 코드 변경 파일은 webcam_detector_node.py, detectors.yaml, 필요 시 setup.py/package.xml 및 의미 있는 웹캠 노드 테스트이다. AMR 노드·공유 Detector 변경은 필요성이 확인될 때 범위를 별도로 검토한다.

## 10. 검증 기준과 남은 결정

- 설정: USB camera_device와 GPU device 구분, 잘못된 장치/모델/클래스/필수값 시작 실패.
- 캡처: open 실패, ret=false, None/빈 배열, read 예외, RGB/BGR 확인, 3채널·dtype·실제 크기.
- 해상도: 요청이 무시되는 장치, 실행 중 크기 변경, 자동 resize 없이 거부.
- 시각: read 직후 획득 stamp 생성, 추론·디버그에서 동일 header 유지, 장시간 read 반환·만료·시계 역행·동일 stamp 생략.
- 관측: 최고 confidence·동률 첫 후보·clip·정규화, 무효 bbox 거부, 미탐지 초기화, map_valid 항상 false.
- 디버그: JPEG 복호화·원본 크기·동일 header, 미탐지 갱신, debug off의 publisher/인코딩 없음, 실패 격리.
- 장애/정리: USB 분리·다른 프로세스 점유·Ctrl+C, 장애 시 관측 재발행 없음, release 및 실패/정상 종료 구분.
- 두 카메라: 장치/source/frame ID/namespace 대응, 독립 read와 출력 확인, 같은 장치 중복 설정 확인.
- 실측: 각 PC의 카메라 1대·debug on/off별 read Hz·탐지 Hz·read 시간·획득→발행 지연·GPU 메모리·USB 처리량·실제 움직임 영상 지연. 두 PC 통합에서는 DDS 수신과 네트워크 지연을 확인한다.
- 버퍼/응답성: 장시간 누적 지연과 USB 분리 시 read 반환·종료 응답 확인. mock 테스트만으로 하드웨어 동작을 보장하지 않음.

남은 결정은 실제 장치 경로·해상도·FPS, camera_frame_id/source, 모델 클래스, capture_rate_hz·image_timeout_s, 각 PC의 GPU 설정과 허용 영상 지연이다. USB 직접 캡처와 카메라별 별도 PC 실행 방식은 확정되었다.

후속 위치 계산·보정 및 별도 웹캠 관측 토픽 계약은 [웹캠 위치 계산 설계](../tob_localization/WEBCAM_LOCALIZATION_DESIGN.md)를 따른다.

TargetObservation에는 영상 크기나 시각 품질 필드가 없다. 노드가 실제 크기를 검사하고 후속 보정/localizer 구성에 같은 조건을 전달한다. 근사 획득 시각과 실제 노출 시각의 차이를 후속 위치 결합 설계에서 고려한다.

## 11. 구현 결과와 실행 절차

### 11.1 구현·검증 결과

- webcam_detector_node: USB VideoCapture, 첫 프레임 검증, 타이머 캡처, BGR 추론, 상대 탐지·디버그 토픽, 획득 header, 만료 검사, 장치 장애 실패 종료 및 release 구현.
- detectors.yaml: /tob/webcam1/webcam_detector_node와 /tob/webcam2/webcam_detector_node의 설정 틀 추가. 기존 Boo 설정 유지.
- 필수 장비값은 camera_device 빈 문자열, 크기·주기·만료 0, target_class_id=-1로 남겨 확인 없이 실행되지 않게 함. 실제 값을 YAML 또는 CLI로 지정해야 함.
- package.xml: 직접 사용하는 std_msgs 메시지 의존성 명시. webcam 실행 진입점은 기존 setup.py 등록을 사용.
- 공유 Detector: 신뢰도 0~1 및 양의 bbox 면적 검증 추가. 기존 회귀 테스트가 확인한 비정상 값 반환 문제를 수정.
- [웹캠 테스트](test/test_webcam_detector_node.py) 32개 포함, Detector·AMR 노드·패키지 설치 테스트 총 87개 통과.
- 새 웹캠 코드·테스트의 ament_flake8(99자 기준), ament_pep257 통과.

검증에서 USB 캡처와 GPU 추론은 모킹하고 실제 NumPy/OpenCV·ROS 메시지 및 격리된 DDS 통신을 사용했다. colcon 빌드는 /tmp의 임시 설치 경로에서 실행해 YAML·모델 설치와 두 namespace의 설정 적용을 확인했다. 실물 카메라를 열거나 GPU 모델 추론을 실행한 결과는 아니다.

### 11.2 실행 준비와 카메라 1대 실행

운영 워크스페이스는 구현 변경 후 다시 빌드해야 한다.

~~~bash
export TOB_REPO=/home/hv-01/Trick_or_Bot
source /opt/ros/jazzy/setup.bash
cd "$TOB_REPO/ros2_ws"
colcon build --packages-select tob_perception
source install/setup.bash
~~~ 

WEBCAM_DEVICE, WEBCAM_WIDTH, WEBCAM_HEIGHT, WEBCAM_CLASS_ID, WEBCAM_RATE_HZ, WEBCAM_TIMEOUT_S는 실장비에서 확인한 값으로 먼저 설정한다. 아래 변수 이름은 예제 전달용이며 실제 값을 임의로 가정하지 않는다.

~~~bash
    ros2 run tob_perception webcam_detector_node --debug --ros-args \
    -r __ns:=/tob/webcam1 \
    --params-file "$TOB_REPO/ros2_ws/src/tob_perception/config/detectors.yaml" \
    -p camera_device:="$WEBCAM_DEVICE" \
    -p image_width:="$WEBCAM_WIDTH" \
    -p image_height:="$WEBCAM_HEIGHT" \
    -p target_class_id:="$WEBCAM_CLASS_ID" \
    -p capture_rate_hz:="$WEBCAM_RATE_HZ" \
    -p image_timeout_s:="$WEBCAM_TIMEOUT_S"
~~~

--debug를 생략하면 탐지만 발행한다. 두 번째 카메라는 별도 터미널에서 namespace를 /tob/webcam2로 변경하고 해당 USB 장치·해상도·모델 설정을 전달한다. 같은 장치 경로를 공유하지 않는다. 다른 namespace를 사용하면 source/camera_frame_id/model_path 등 해당 노드의 필수 설정도 직접 전달하거나 YAML 노드 경로를 맞춘다.

확인 토픽은 /tob/webcam1/perception/pumpkin_detection(TargetObservation), /tob/webcam1/debug/image/compressed(CompressedImage)이다. 탐지 확인·영상 확인 과정에서는 실제 출력 시각·갱신율·장치 장애·버퍼 지연을 함께 검증한다.

## 12. 정량 기록 및 실제 YOLO 성능 평가

[정량 기록 안내](test_reports/README.md)의 record_tests.py로 JUnit·로그·JSON·Markdown을 생성한다. --webcam 지정 시 실제 USB 캡처·CUDA 추론의 CSV와 성능 요약도 생성한다. 각 실행은 별도 UTC 디렉터리에 저장한다.

[2026-10-12 캡처 분리 측정](test_reports/20261012T100627.797159Z/REPORT.md)의 결과:

| 항목 | 결과 |
|---|---:|
| 기능·회귀·설치 검증 | 87/87 통과 |
| 실제 USB/CUDA 성능 실험 | 1개 정상 실행; 최소 FPS 합격 기준은 아직 미설정 |
| 캡처만 측정 | 153프레임, 15.25 FPS |
| 같은 프레임 반복 추론 | 200회, 80.06 FPS |
| USB+Detector | 461프레임/30.025초, 15.35 FPS |
| 실시간 Detector 호출 p95 | 17.911 ms |
| read+Detector 주기 p95 | 69.867 ms |
| 목표 30 FPS 주기(33.333 ms) 초과 | 99.57% |

조건은 /dev/video4, 640×480, 카메라 요청·보고 30 FPS, RTX 3060 Laptop GPU, web_cam.pt, FP32이다. 워밍업은 측정에서 제외한다. 최종 실시간 구간의 후보 감지 프레임은 0개이며 이는 해당 장면의 모델 출력이다. 독립 정답이 없어 미탐지 여부·정확도를 판정하지 않는다.

카메라 캡처만 수행해도 약 15 FPS이므로 현재 측정에서는 입력 공급률이 주요 제한으로 보인다. 카메라 노출·드라이버·전송 중 구체적인 원인은 아직 확인하지 않았다. 명목 30 FPS 지원과 현재 실제 입력 공급률은 구분한다.

성능 실험은 주기 제한 없이 Detector를 직접 호출하며 ROS 발행·JPEG 디버그·센서 버퍼 지연은 측정하지 않는다. 기능 testcase 통과나 성능 실험 정상 실행을 30 FPS 달성으로 해석하지 않는다. 원본 CSV·JUnit·JSON의 수치와 테스트 수를 교차 검증했다.

webcam2도 --camera webcam2 옵션으로 동일 조건의 순차 측정을 완료했다. 캡처+Detector 750프레임/30.034초, 24.97 FPS, Detector p95 16.360 ms, 전체 주기 p95 42.652 ms였다. 카메라 FPS는 30을 요청했으나 25를 보고했다. 기능·회귀 87개 및 성능 실험 1개가 정상 실행됐으며 30 FPS 달성 판정과 구분한다.

[webcam2 원본 보고서](test_reports/20261012T101837.870395Z-webcam2/REPORT.md), [카메라별 비교](test_reports/WEBCAM_COMPARISON.md), [실제 ROS/JPEG 포함 실물 테스트 방법](test_reports/WEBCAM_HARDWARE_TEST.md)에 기록했다. 설정 선택은 source·frame ID·config key와 함께 기록하며 같은 /dev/video4를 가리키는 현재 두 설정은 동시에 실행하지 않는다.
