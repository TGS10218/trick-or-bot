# 웹캠 bbox → map 좌표: 최소 구조 설계

- 개정일: 2026-10-13
- 상태: 최소 구조 구현·자동 검증·임시 패키지 설치 확인 완료. 메시지 필드는 유지하고 토픽별 계약 주석을 반영했다.
- 요구사항: webcam_detector_node의 TargetObservation을 받아 bbox 대표점을 호모그래피로 map 좌표로 변환하고 /tob/target/webcam_observation으로 전달한다.
- 배포: 카메라마다 다른 PC에서 detector와 localizer를 실행한다.
- 구조: localizer 노드 1개 유형, 탐지 subscription 1개, 관측 publisher 1개, 시작 시 읽는 보정 파일 1개.
- 핵심 계약 제안: 웹캠 토픽의 map_valid는 지도 좌표 유효성만 의미한다. distance_m은 미제공이다. 기존 직접 관측 토픽의 거리 계약은 유지한다.

## 1. 이전 설계의 재검토

| 이전 요소 | 판단 | 이번 설계 |
|---|---|---|
| 카메라별 localizer, 기존 보정 도구 재사용 | 필요 | 유지 |
| Boo pose subscription·최근접 버퍼·skew 검사 | 좌표 변환 요구에 없음 | 제거 |
| Boo 위치 누락 시 웹캠 좌표도 무효화 | 독립적인 위치 제보를 불필요하게 막음 | 제거 |
| 새로운 거리 유효성 필드/메시지 유형 | 현재 요구가 좌표 제공이므로 불필요 | 추가하지 않음 |
| bbox anchor 선택 옵션과 보정 도구 CLI 확장 | 구현할 방식이 한 가지 | 하단 중심으로 고정, 옵션 추가하지 않음 |
| 지도 식별 문자열의 런타임 이중 설정 | 실물 지도 정렬을 증명하지 못함 | 보정 기록·배포 확인으로 관리 |
| 보정 최대 오차 파라미터와 운영 승인 시작 검사 | 수학적 입력 검사와 실물 정확도 검증의 책임이 섞임 | 파일 구조 검사는 시작 시, 정확도 합격은 보정 단계에서 |
| localizer 해상도 파라미터와 보정 해상도 이중 보관 | 실제 이미지 크기를 메시지로 확인할 수 없음 | 보정 크기를 사용, detector 설정은 배포 시 대조 |
| FSM 목표 선택·Nav2 접근·잡힘 정책 | 생산자 기능과 다른 책임 | 별도 연동 계약으로 분리 |
| 유효 영역·분모·bbox·시각 검사 | 잘못된 목표 발행을 막는 필수 검사 | 유지 |

최소화의 대상은 노드·입력·상태·설정·책임이다. 수학적 검사, 메시지 의미, 오류 경계와 테스트는 생략하지 않는다.
메시지 주석의 기존 계약을 그대로 유지해야 한다면 좌표만 제공하는 이 구조는 사용할 수 없다.
그 경우 Boo 위치 결합이 필요하다. 이번 제안은 그 의존성을 추가하는 대신 토픽별 의미를 명확히 정리하는 안이다.

## 2. 구성과 책임

```mermaid
flowchart LR
  D[webcam_detector_node] -->|TargetObservation: bbox| L[webcam_localizer_node]
  H[camera_mapping.yaml: H·크기·영역] -->|시작 시 1회 읽기| L
  L -->|/tob/target/webcam_observation| C[boo_controller_node → FSM]
  L -->|같은 관측| G[game_manager_node]
```

PC A는 /tob/webcam1, PC B는 /tob/webcam2 namespace를 사용한다.
각 노드는 자기 카메라의 탐지와 보정만 처리한다. localizer 내부에 여러 카메라 관리·선택·병합을 넣지 않는다.
같은 PC의 두 USB 장치 동시 구동은 이번 검증 항목이 아니다.

| 항목 | 고정 구조 |
|---|---|
| 노드 이름 | webcam_localizer_node |
| 입력 | 상대 perception/pumpkin_detection, TargetObservation |
| 출력 | 절대 /tob/target/webcam_observation, TargetObservation |
| 입력 식별 | 보정 파일의 source와 camera_frame_id에 정확히 일치 |
| 지도 좌표계 | map, 단위 m, 바닥 평면 z=0 |
| QoS | 입력·출력 RELIABLE / VOLATILE / KEEP_LAST / depth=1 |
| 실행 | 단일 executor, 탐지 callback에서 순차 처리 |
| 발행 계기 | 새 탐지 메시지 수신. 타이머·pose 수신·이전 관측 재발행 없음 |

USB·영상·모델 추론은 detector 책임이다. localizer는 영상/JPEG, TF, 두 로봇 pose를 구독하지 않는다.
보정 도구는 오프라인 H 계산을 담당한다. localizer는 저장된 H를 읽어 적용하며 재학습하지 않는다.
controller와 game manager는 웹캠 관측을 별도 입력으로 받는다. 행동·게임 판정은 해당 소비자의 책임이다.

## 3. TargetObservation의 토픽별 계약

현재 .msg의 map_valid 주석은 감지와 두 로봇 위치의 유효성을 묶는다.
좌표만 제공하려면 아래 계약을 먼저 docs/interfaces.md, .msg 주석, 소비자 문서에 반영해야 한다.
필드 추가·삭제·타입 변경은 하지 않는다. 계약 정리 없이 map_valid=true와 거리 0을 발행하지 않는다.

| 항목 | /tob/target/observation | /tob/target/webcam_observation |
|---|---|---|
| 역할 | Boo 직접 탐지에 결합한 관측 | 고정 웹캠 bbox에서 계산한 위치 제보 |
| source | boo_camera | webcam1 또는 webcam2 |
| map_valid | 지도 위치 및 기존 거리 결합의 유효성 | 호모그래피 지도 좌표의 유효성 |
| target_position | 기존 Pumpkin 위치 표본 | 웹캠 대표 픽셀의 바닥 map 좌표 |
| distance_m | 기존 Boo–Pumpkin 평면 거리 | 항상 0.0, 미제공·사용 금지 |
| 잡힘 판정 | 기존 규칙 | 이번 위치 변환 기능에서 허용하지 않음 |

공통 map_valid 설명은 지도 좌표 유효성으로 정리하고, 거리 제공 조건은 토픽별 계약으로 명시한다.
거리 0은 실제 두 로봇이 겹쳤다는 뜻이 아니다. 웹캠 소비자는 토픽으로 이 계약을 구분한다.
직접 관측 localizer와 소비자의 기존 동작은 유지한다. 웹캠 관측을 직접 관측 토픽으로 중계하지 않는다.

### 3.1 필드별 생성 규칙

출력은 매 입력마다 새 TargetObservation으로 만든다. 입력 메시지를 그대로 수정하거나 전체 복사하지 않는다.

| 필드 | 정상 탐지·변환 성공 | 정상 미탐지 | 탐지는 정상, 변환 불가 |
|---|---|---|---|
| header | 입력 획득 stamp·카메라 frame 복사 | 동일 | 동일 |
| source | 보정 파일과 대조한 입력 source | 동일 | 동일 |
| detected | true | false | true |
| confidence·bbox | 검증한 입력 유지 | 모두 0 | 검증한 입력 유지 |
| map_valid | true | false | false |
| target_position.header | 입력 stamp, frame_id=map | 기본값 | 기본값 |
| target_position.point | x_map,y_map,0 | 기본값 0,0,0 | 기본값 0,0,0 |
| distance_m | 0.0, 미제공 | 0.0, 미제공 | 0.0, 미제공 |

무효 위치의 기본 header는 stamp=0, frame_id=''. map_valid=false일 때 원점 좌표로 소비하지 않는다.
header.frame_id는 카메라 프레임이며 map으로 덮어쓰지 않는다. target_position.header만 map을 사용한다.
좌표의 stamp는 변환 완료 시각이 아니라 입력 획득 시각이다.

## 4. 대표 픽셀과 호모그래피 계산

초기 구현의 대표점은 bbox 하단 중심 한 가지로 고정한다. 선택 전략·offset·플러그인 구조를 만들지 않는다.
이는 바닥점의 근사이며 펌킨 로봇 기준점과 같다고 단정하지 않는다.
바닥 호모그래피는 평면 간 대응이므로 물체 중심처럼 바닥 위의 점에는 높이 오차가 생길 수 있다.
근거: [OpenCV 호모그래피 설명](https://docs.opencv.org/4.13.0/d9/dab/tutorial_homography.html).

정규화 bbox를 cx,cy,bw,bh, 보정 영상 크기를 W,H, 행렬을 M이라 하면:

```text
left   = cx - bw/2
right  = cx + bw/2
 top   = cy - bh/2
bottom = cy + bh/2
u = cx * W
v = bottom * H
q = M @ [u,v,1]
x_map = q[0] / q[2]
y_map = q[1] / q[2]
z_map = 0
```

NumPy float64로 계산한다. 실제 영상이나 bbox를 resize하지 않는다. 픽셀 반올림도 하지 않는다.

입력 검사 순서:

1. detected=true이면 confidence와 bbox 네 값이 유한하고 confidence는 0~1이다. 임계값 재필터는 detector 책임이다.
2. cx,cy는 0~1, bw,bh는 0 초과~1이어야 한다.
3. 복원한 네 변이 정규화 영상 범위 안에 있어야 한다. float32 직렬화 오차를 위해 경계 검사에만 EPS=1e-6을 허용한다.
4. 실제 계산한 하단 중심은 0<=u<W, 0<=v<H여야 한다. bbox 바닥이 H에 걸리면 잘린 바닥점으로 무효 처리한다.
5. 대표점은 보정 유효 다각형 내부 또는 경계여야 한다. 영역 밖이면 map_valid=false로 발행한다.
6. q 계산 후 abs(q[2]) <= 1e-12*norm(M[2])*norm([u,v,1])이면 불안정한 분모로 거부한다.
7. 나눈 x,y가 유한하면 좌표를 설정하고 map_valid=true로 만든다.

EPS는 입력 경계 검사 전용이다. bbox나 대표점을 clip해서 다른 위치로 바꾸지 않는다.
3×3 행렬의 크기 정규화는 시작 시 한 번 수행해 같은 변환의 스케일에 따라 검사가 달라지지 않도록 한다.
Geometry Point의 x,y,z는 float64이다. 이 경로에는 float32 거리 계산·거리 범위 검사가 없다.

실물 하단 중심 검증이 실패하면 같은 구조의 대표점 수식과 보정 기준을 수정한다.
검증하지 않은 bbox 중심 대체나 임의 offset으로 정확도를 주장하지 않는다.

## 5. 보정 파일: 기존 형식 재사용

tools/calibrate_webcam.py의 schema_version: 1 및 cameras[camera_id] 구조를 그대로 사용한다.
새 보정 파일 유형이나 런타임 설정 파일을 만들지 않는다.

| 필드 | localizer의 사용·검사 |
|---|---|
| schema_version | 정수 1 |
| cameras[camera_id] | 선택 카메라 존재, mapping 타입 |
| camera_id/source/camera_frame_id | 비어 있지 않은 문자열, camera_id는 선택 키와 일치 |
| image_size | 양의 정수 width/height |
| map_frame/map_units/plane | map / m / ground |
| transform_direction | image_pixels_to_map_metres |
| image_processing | crop/resize/flip/undistort가 모두 false |
| homography | 숫자 3×3, bool 거부, 유한값, norm>0, 정규화 후 rank=3 |
| valid_image_polygon_px | 영상 내 유한한 최소 3개 꼭짓점, 중복 없음, 비자기교차 볼록 영역, 면적>0 |
| bbox_anchor | 기존 null 또는 bottom_center 허용. 다른 명시적 값은 불일치로 시작 실패 |

bbox_anchor=null은 기존 도구가 대표점을 저장하지 않았다는 의미다.
이번 localizer는 bottom_center로 고정되어 있으므로 null 때문에 도구 CLI와 테스트를 확장하지 않는다.
기동 로그에 적용한 anchor를 기록하고, 실물 검증 기록에 하단 중심을 사용했음을 남긴다.

correspondences, fit_error, validation, points_sha256, calibrated_at_utc, map_reference는 보정 기록이다.
H 적용에 필요하지 않은 기록이 누락됐다는 이유만으로 수학적 동작을 막지 않는다.
다만 운영 투입 전 독립 검증과 지도 정렬을 실제로 확인해야 한다. 코드 실행 가능과 운영 정확도 합격은 별개의 기준이다.

## 6. 보정 작업의 구체적 절차

1. 각 PC의 카메라 위치·방향·해상도·영상 처리 조건을 고정한다. 현재 detector는 crop/resize/flip/undistort를 하지 않는다.
2. 바닥에 분산된 최소 4개 비공선 대응점의 원본 픽셀(u,v)과 동일한 물리 위치의 map 미터 좌표(x,y)를 측정한다.
3. 기존 tools/webcam_map_points.yaml에 카메라별 동일 ID 쌍으로 기록한다. map 원점·축·단위는 Boo/Nav2와 일치해야 한다.
4. 계산에 쓰지 않은 추가 지점을 두 목록 모두 role: validation으로 넣는다. 계산점 오차는 정확도 합격 기준으로 쓰지 않는다.
5. 기존 도구로 H와 검증 오차를 계산해 기존 camera_mapping.yaml에 저장한다.
6. 사전에 정한 허용 최대 지도 오차에 대해 validation.statistics.max_m을 확인한다. 허용 수치를 임의로 확정하지 않는다.
7. 실제 펌킨 bbox 하단 중심을 위치·방향별로 변환해 목표로 사용할 바닥 위치와의 오차를 확인한다.
8. 각 PC의 detector image_width/height와 해당 보정 image_size를 대조하고 운영 지도의 정렬을 검증한다.
9. 통과한 보정 파일과 측정 조건·오차 기록을 함께 배포한다. 카메라 이동·크기·영상 처리·지도 변경 시 재보정한다.

예시 실행 경로는 저장소 루트 기준이다:

```bash
python3 tools/calibrate_webcam.py --camera webcam1 \
  --output ros2_ws/src/tob_localization/config/camera_mapping.yaml
```

기존 엔트리를 교체할 때만 도구의 --overwrite를 사용한다. 실제 측정값을 이 설계에 대신 채우지 않는다.
현재 좌표 파일은 두 카메라 모두 계산점만 있으므로 운영 정확도 확인을 위한 독립 검증점이 추가로 필요하다.

TargetObservation에는 영상 크기가 없다. localizer는 메시지만으로 실제 프레임 크기를 확인할 수 없다.
이 한계는 detector의 런타임 크기 검사와 배포 전 설정 대조로 처리한다. 추가 영상 구독·크기 필드를 만들지 않는다.

## 7. 런타임 설정과 상태

파라미터는 다음 네 개만 둔다. 토픽 변경은 ROS remapping을 사용한다.

| 파라미터 | 기본/검사 |
|---|---|
| camera_id | 빈 값 시작 실패, cameras의 선택 키 |
| calibration_file | config/camera_mapping.yaml, 상대 경로는 설치된 tob_localization share 기준 |
| detection_timeout_s | 0.0 기본으로 시작 거부, 실제 소비 지연 기준에 맞춘 양의 유한값 필수 |
| future_tolerance_s | 0.0, 0 이상 유한값. 실측 시계 오차 허용이 필요할 때만 지정 |

일반 ROS 파라미터 use_sim_time은 false여야 하며 true 전환을 시작/실행 중 모두 거부한다.
네 파라미터는 read-only다. 보정 파일은 시작 시 한 번 읽고 재실행으로 변경한다.

지속 상태는 보정값(M,W,H,다각형,source,frame), 시간 제한, publisher/subscriber,
last_clock_ns, last_detection_ns만 가진다. 과거 관측·pose·프레임 버퍼는 없다.

명시적 클래스는 WebcamLocalizerNode(Node) 하나다. 데이터 모델·설정 객체·예외 계층·범용 변환 프레임워크는 추가하지 않는다.
함수 경계는 __init__, _detection_callback, _bbox_to_map, main으로 충분하다.
보정 로딩 검사가 길어지면 같은 파일 안의 _load_calibration 함수로 분리한다. 수식은 _bbox_to_map에서 한 번만 구현한다.

## 8. 시작과 callback의 실행 규칙

시작은 파라미터 검사 → 보정 파일 검사 → 보정 상태 저장 → pub/sub 생성 → 단일 executor spin 순서다.
시작 로그에는 노드 namespace, 파일 경로, source/frame, 크기, map, anchor, 해석된 토픽을 기록한다.
설정·파일 오류는 실패 코드로 종료하고 생성된 노드/ROS 자원을 정리한다.

탐지 callback은 다음 순서로 처리한다.

| 단계 | 입력·검사 | 처리·실패 |
|---|---|---|
| F01 | 현재 ROS/monotonic 시각 | ROS 역행이면 마지막 탐지 stamp 초기화, 현재 관측 생략 |
| F02 | source·카메라 frame·탐지 단계 map_valid=false | 불일치 발행 생략, 순서 상태 변경 없음 |
| F03 | stamp>0, -future_tolerance<=now-stamp<=timeout | 만료/미래 발행 생략 |
| F04 | last_detection_ns 대비 stamp 증가 | 동일/역순 발행 생략, 시각을 인위적으로 증가시키지 않음 |
| F05 | 정상 탐지 bbox 또는 정상 미탐지의 confidence/bbox=0 | 구조 오류 발행 생략, 정상 입력은 last_detection_ns 기록 |
| F06 | 새 TargetObservation | header/source 복사, detected·검증 필드 설정, 위치/거리 기본값 |
| F07 | detected=true인 bbox | 대표점·영역·H 적용, 성공만 좌표/map_valid 설정 |
| F08 | 최종 ROS 시각·처리 monotonic 경과 | 만료/역행이면 발행 생략, 역행 시 순서 상태 초기화 |
| F09 | 완성된 메시지 | publish 1회. 실패 로그, 재시도 없음 |

F08에서는 최종 now-stamp도 허용 구간 안이어야 한다. monotonic 처리시간도 timeout 이하인지 검사한다.
서로 다른 PC의 monotonic 값을 비교하지 않는다. callback 전에 생긴 네트워크 지연은 동기화된 ROS 원본 stamp로 검사한다.
정상 입력의 영역 밖·불안정한 변환도 처리된 관측이므로 순서 기록을 갱신하고 무효 좌표 관측을 발행한다.
미탐지와 변환 실패를 구분하고, 잘못된 bbox를 정상 미탐지로 바꾸지 않는다.

입력 오류·변환 불가·publish 실패는 해당 관측에서 종료하며 다음 callback은 계속 처리한다.
예상한 영역/분모 실패는 검사 결과로 처리한다. 예상 밖 계산/메시지 생성 예외는 기록하고 해당 관측 발행을 생략한다.
오류 로그는 source·stamp·이유만 포함하며 전체 메시지·영상 데이터를 출력하지 않는다.
주기적 미탐지 발행이 없으므로 입력 단절 판단은 소비자의 원본/수신 최신성 검사 책임이다.

## 9. 소비자에게 전달하는 계약과 담당 범위

사용자 요청에 따라 tob_control·tob_game에 추가했던 변경은 모두 롤백했다.
수신 연동·FSM 입력 방식·게임 처리 방식은 각 파트 담당자가 본인의 방향성으로 구현한다.
이번 구현 완료 범위는 /tob/target/webcam_observation의 좌표 발행까지다.
두 소비자를 가져오는 통합 테스트 및 localizer의 소비자 테스트 의존성도 제거했다.

담당자에게 전달할 생산자 계약은 다음과 같다.

- source는 webcam1/webcam2, 원본 header는 획득 stamp와 카메라 frame이다.
- detected/map_valid가 모두 true일 때 target_position은 같은 stamp의 map 미터 좌표다.
- distance_m=0은 미제공이며 잡힘·근접 거리 판단에 사용하지 않는다.
- 미탐지와 변환 불가는 서로 구분해 발행하며 잘못된 입력·만료는 발행하지 않는다.
- 과거 좌표를 새 stamp로 재발행하지 않으므로 수신자는 입력 단절과 만료를 검사해야 한다.
- source별 순서·무효화·복수 카메라 선택과 기존 직접 관측 분리는 소비자의 책임이다.

## 10. 구현 변경 범위와 완료 기준

| 파일 | 최소 변경 |
|---|---|
| tob_localization/webcam_localizer_node.py | 노드 1개, 보정 로딩·bbox 변환·callback·main |
| tob_localization/setup.py | 기존 console_scripts에 webcam_localizer_node 진입점 추가 |
| tob_localization/package.xml | 실제 추가 import 의존성만 명시. NumPy/YAML/ament는 기존 사용 가능, 다각형 검사에 OpenCV를 사용하면 python3-opencv 추가 |
| tob_localization/config/camera_mapping.yaml | 기존 도구의 실제 보정 결과 저장 |
| tob_interfaces/msg/TargetObservation.msg | 필드 유지, map_valid·distance_m의 토픽별 주석 정리 |
| docs/interfaces.md·소비자 README | 웹캠 좌표 전용 계약 및 거리 미제공 명시 |
| localizer 테스트 | 수식·시각·오류·설치/DDS의 실제 동작 검증 |
| controller·game manager | 이번 변경 범위에서 제외. 각 파트 담당자가 수신 연동 구현 |

새 launch 파일·설정 파일은 필수가 아니다. 첫 실행은 기존 ROS CLI와 remapping/파라미터로 충분하다.
배포 자동화가 실제로 필요할 때 기존 launch에 연결한다. 보정 도구는 현재 요구를 이미 충족하므로 기능을 확장하지 않는다.

자동 검증 사례:

1. 알려진 H와 bbox로 기대 map 좌표를 계산한다. bbox 중심을 사용하면 실패하는 사례를 포함한다.
2. 정상 미탐지와 변환 불가의 필드·stamp·map_valid·거리 미제공 계약을 확인한다.
3. bbox의 NaN/무한값/범위/0면적, 잘린 하단, 영역 내부/경계/외부, 분모 불안정을 확인한다.
4. 파일 누락·스키마·행렬·다각형·변환 방향·영상 처리 불일치는 시작 실패한다.
5. 오래됨·미래·동일/역순 stamp·시계 역행·처리 중 만료와 정상 후속 입력 회복을 확인한다.
6. namespace별 탐지 구독과 공통 출력 토픽의 source/header/좌표를 실제 ROS 메시지·DDS로 확인한다.
7. use_sim_time 실행 중 변경 거부, 진입점·보정 파일 설치를 확인한다.
8. 소비자 통합 검증은 각 파트의 수신 연동 구현 이후 별도로 수행한다.

합성 계산 검증과 실물 정확도 검증은 구분한다. 실물 통합은 각 PC에서 단독 카메라로 수행한 뒤
공통 네트워크의 원격 소비자가 두 source를 받는지 확인한다. ROS domain·DDS discovery·QoS·시계 동기화를 함께 확인한다.
획득→수신 지연, 단절 후 만료, 위치·방향별 실제 map 오차를 측정한다.
획득 stamp는 detector read 반환 시각의 근사값이므로 USB/드라이버의 기존 버퍼 지연은 이 검사만으로 검출되지 않는다.

## 11. 결론과 확정해야 할 사항

최소 구조는 탐지 수신 → 고정 대표점 → 저장된 H 적용 → 좌표 관측 발행이다.
Boo pose, 거리 계산, 과거 표본 버퍼, 다중 카메라 중계·선택 노드, 새 메시지 유형은 필요하지 않다.

구현 전에 정리할 계약은 웹캠 토픽의 좌표 전용 map_valid와 distance_m 미제공 의미다.
사용자의 설계 기반 구현 요청에 따라 메시지 주석·인터페이스에 좌표 전용 계약을 반영했다. 소비자 변경은 롤백했다.
실물 보정에서는 하단 중심의 적합성·독립 검증점·허용 지도 오차·시각 허용값을 정한다.
FSM/게임의 행동 정책은 이 변환 구조와 분리하여 소비자 요구사항으로 구체화한다.

## 12. 실행 및 검증 기록

카메라별 PC에서 패키지 빌드 후 아래와 같이 실행한다. `TOB_WEBCAM_TIMEOUT_S`는 소비자의
허용 관측 지연에 맞춰 설정한 양수이며 임의 실측값을 기본으로 가정하지 않는다.

```bash
source /opt/ros/jazzy/setup.bash
cd ros2_ws
colcon build --packages-select tob_interfaces tob_localization
source install/setup.bash
ros2 run tob_localization webcam_localizer_node --ros-args \
  -r __ns:=/tob/webcam1 \
  -p camera_id:=webcam1 \
  -p detection_timeout_s:="$TOB_WEBCAM_TIMEOUT_S"
```

두 번째 PC는 namespace와 camera_id를 webcam2로 변경한다.
기본 보정 파일은 패키지 share/config/camera_mapping.yaml이다. 외부 파일은 calibration_file에 절대 경로를 지정한다.
기존 detector의 namespace·해상도·source·frame과 대응하도록 실행한다.
localizer의 timeout은 각 담당자가 정하는 소비자의 허용 관측 지연과 맞춘다.

현재 보정은 기존 tools/webcam_map_points.yaml의 각 6개 계산점에서 생성했다.
webcam1 fit 최대 오차 약 0.01774m, webcam2 약 0.05006m이며 독립 validation은 둘 다 not_provided다.
이 수치는 실물 bbox 하단 중심의 위치 정확도나 운영 합격을 의미하지 않는다.
controller/FSM·game manager의 수신 연결은 이번 작업에 포함하지 않는다.

롤백 전 검증 기록(2026-10-13): 당시 변경 관련 기능·회귀 테스트 205개 통과.
당시 새 localizer 및 두 테스트 파일의 ament_flake8(99자 기준)·ament_pep257 통과. 소비자 테스트는 롤백 시 제거했다.
/tmp 임시 경로에서 tob_localization/tob_control/tob_game을 빌드하고,
설치된 localizer 진입점·두 카메라 보정 파일·namespace별 실제 노드 시작을 확인했다.
합성 탐지의 실제 DDS 변환 출력을 확인했다. 당시 controller/game manager 수신 코드·테스트는 이후 롤백했다.
Nav2 액션 클라이언트는 테스트 대역을 사용했다. 실물 USB·GPU 추론·PC 간 DDS 검증은 수행하지 않았다.
별도 도킹 테스트는 환경의 irobot_create_msgs 누락으로 실행하지 못했다.

롤백 후 검증: test_webcam_consumers.py를 제거하고 test_webcam_publication.py로 대체했다.
실제 localizer callback·ROS 메시지와 mock publisher/subscriber로 정상 탐지·미탐지·변환 불가의
전체 필드, 잘못된 입력·만료·역순·시계 역행 시 무발행, publish 실패 후 다음 관측 회복을 검증한다.
mock pub/sub·localizer·기존 위치 결합·보정 테스트 총 87개 통과, 새 테스트의 flake8·pep257 통과.
tob_control·tob_game의 작업 트리 diff가 없음을 확인했다.
