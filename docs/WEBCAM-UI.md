# 실제 웹캠 감지와 웹캠존 바닥 표시

카메라별 원본 `tob_interfaces/msg/TargetObservation`의 유효한 `detected` 값을 기존 웹캠존에 표시한다. 화면의 펌킨 좌표, 부채꼴 진입, 지도 좌표 추정 성공 여부로 감지를 대신 판단하지 않는다. Boo 추적 연결, 게임 판정, 카메라 보정과 로봇 이동은 이 연결의 범위에 포함하지 않는다.

## 설정과 카메라 대응

`backend/config/robot.yaml`의 `webcam_ui`를 사용한다. `ROBOT_CONFIG`로 다른 설정 파일을 선택하면 그 파일의 같은 키를 읽는다.

```yaml
webcam_ui:
  timeout_s: 0.5
  future_tolerance_s: 0.05
  cameras:
    - source: webcam1
      topic: /tob/webcam1/perception/pumpkin_detection
      expected_frame: webcam1_camera_frame
      zone_id: webcam1
    - source: webcam2
      topic: /tob/webcam2/perception/pumpkin_detection
      expected_frame: webcam2_camera_frame
      zone_id: webcam2
```

이번 대응은 사용자가 확인한 **webcam1 = 오른쪽 아래, webcam2 = 왼쪽 중간**에 따른다. 카메라 번호나 배열 순서에서 추정한 대응이 아니다. 다른 설치 환경에서는 실제 카메라의 위치와 화면 존 ID를 확인한 뒤 `zone_id`를 지정한다. 확인하지 못한 카메라는 `zone_id: null`로 둔다. 설정 자체가 없거나 `cameras: []`이면 연결하지 않는다. `robot_sim.yaml`은 `cameras: []`로 두어 기존 Gazebo 환경에서 실물 웹캠을 임의 연결하지 않는다.

2026-10-14: 웹캠 존 id를 ROS 출처와 같은 `webcam1`/`webcam2`로 바꿨다(옛 `webcam-3-2` → `webcam1`, `webcam-2-1` → `webcam2`).

현재 레벨에 없는 `zone_id`는 표시 대상에서 제외한다. 예를 들어 레벨 2에는 왼쪽 `webcam2`만 있으므로 오른쪽 카메라의 관측으로 새 존을 만들지 않는다. 레벨 3~5에서는 두 ID를 사용한다. 감지 연결은 배치 YAML의 위치·방향·거리를 변경하지 않는다. 이후 사용자 조정으로 레벨 3~5 오른쪽 webcam1는 range_m=2.0, fov_rad=0.7853981633974483(전체 45°)이며 왼쪽은 기존 전체 25°를 유지한다.

위 토픽과 frame은 `ros2_ws/src/tob_perception/config/detectors.yaml`의 네임스페이스, 상대 `detection_topic`, `source`, `camera_frame_id`와 일치한다. 실행 시 remapping 또는 detector 설정을 바꾸면 이 설정도 실제 출력에 맞춰야 한다. `/tob/target/webcam_observation`, 영상, 디버그 JPEG는 이 표시를 위해 추가 구독하지 않는다.

`timeout_s: 0.5`는 표시가 통신 단절 후 오래 남지 않도록 정한 개발 기본값이다. 설정된 30 Hz 캡처 주기를 기준으로 약 15프레임 간격에 해당하지만, 추론 속도나 네트워크 지연을 측정한 결과는 아니다. `future_tolerance_s: 0.05`도 작은 시계 차이를 허용하는 개발 기본값이며 실측 보정값이 아니다. 실물 PC의 시각 동기화와 실제 수신 간격을 확인해서 조정한다. ROS 시각을 공유하는 시뮬레이션에서는 detector와 backend의 `use_sim_time`도 일치해야 한다.

## 데이터 전달과 만료

```text
webcam detector의 원본 TargetObservation
  → RosBridge의 카메라별 캐시
  → Game asyncio 루프의 유효 상태 동기화
  → interactions_msg().webcams + 동일한 유효 감지의 HUD cc
  → 기존 /ws/game
  → engine.interactions
  → PlayerPage artZonePreview → QuarterView
  → createInteractionEnvironment의 ID별 setVisualState({ detected })
  → 기존 watcher fan / border
```

ROS 콜백은 캐시만 갱신하고 게임 상태나 WebSocket을 직접 변경하지 않는다. 게임 루프가 스냅샷을 읽으며 원본 stamp의 ROS 시각 기준 나이와 monotonic 수신 경과시간을 모두 검사한다. 원본 stamp가 오래되었거나 허용 범위보다 미래인 입력, 잘못된 source/frame, 카메라별 중복·역순 입력은 채택하지 않는다. 중복 입력으로 수신 timeout을 연장하지 않는다.

새 정상 `detected=false` 관측은 다음 게임 루프에서 해당 카메라만 해제한다. 메시지가 더 오지 않아도 주기적인 스냅샷 검사로 만료된다. 기본 0.5초는 관측 유효기간이며 실제 화면 반영에는 다음 게임 루프 검사(주기 0.1초)와 전송 시간이 더해질 수 있다. UI 전송은 관측 프레임마다 하지 않고 유효 상태가 달라졌을 때 한다. `map_valid=false`인 감지도 바닥을 켤 수 있으며 지도 좌표가 없으면 `target`은 `null`이다. Boo 카메라 감지 캐시는 별도로 유지한다. 이 표시 연결로 `tracking: unlinked`를 바꾸지 않는다.

게임 진행 중에만 경고를 켠다. 새 회차, 레벨 변경, 재시작, 일시정지/재개 경계에서 이전 관측을 버리고 새로운 관측을 요구한다. `pumpkin_cloaked`와 `cloak_blocks_webcams`가 모두 참이면 UI 유효 감지는 꺼진다. 망토 해제 후에도 망토 사용 전·중의 관측을 재사용하지 않는다. 망토 시간이나 판정은 기존 GameState를 그대로 따른다.

WebSocket 재접속 시 서버가 만료를 반영한 현재 스냅샷을 보낸다. 브라우저에서 연결이 끊기면 웹캠의 `detected`/`target`과 HUD `cc`만 해제하며 트릿 진행도, 아이템, 효과 등 다른 interaction 상태를 유지한다. 새 연결의 스냅샷이 도착하면 이를 반영한다.

바닥은 기존 `MeshBasicMaterial`의 `color`와 `opacity`를 변경한다. 감지 시 면과 테두리를 선명한 빨강으로 바꾸고, 해제 시 기존 기본색과 투명도로 정확히 복원한다. 웹캠별 재질은 독립적이며 무거운 조명, bloom, 모델이나 텍스처를 추가하지 않는다. 기존 파수꾼 반응도 유지한다.

## 실물 확인 명령

실제 detector가 이미 실행 중인 환경에서 아래 읽기 명령으로 확인한다. backend와 detector가 같은 ROS domain을 사용하는지 확인하고, 필요한 workspace를 source한다. 이 명령들은 로봇을 실행하거나 이동시키지 않는다.

```bash
cd /home/may/trick_or_bot/Trick_or_Bot
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
printenv ROS_DOMAIN_ID RMW_IMPLEMENTATION
ros2 topic list -t --no-daemon
ros2 topic info -v /tob/webcam1/perception/pumpkin_detection
ros2 topic info -v /tob/webcam2/perception/pumpkin_detection
```

두 토픽의 타입은 `tob_interfaces/msg/TargetObservation`이어야 한다. 현재 저장소 detector 발행 QoS는 RELIABLE / VOLATILE / KEEP_LAST / depth 1이다. UI 구독은 이에 호환되는 BEST_EFFORT / VOLATILE / KEEP_LAST / depth 1을 사용한다.

```bash
ros2 topic echo /tob/webcam1/perception/pumpkin_detection \
  tob_interfaces/msg/TargetObservation --once --timeout 5 \
  --qos-reliability best_effort --qos-durability volatile --qos-depth 1
ros2 topic echo /tob/webcam2/perception/pumpkin_detection \
  tob_interfaces/msg/TargetObservation --once --timeout 5 \
  --qos-reliability best_effort --qos-durability volatile --qos-depth 1
```

출력에서 source, `header.frame_id`, `header.stamp`, `detected`를 확인한다. 지도 좌표가 없는 원본 detector 출력은 정상적으로 `map_valid=false`일 수 있다. 각 카메라에만 Pumpkin을 보여서 확인된 화면 존에만 빨간불이 켜지는지 확인한다. 미감지, 카메라 발행 중단, 일시정지/재개, 망토 시작/해제, 새 회차와 브라우저 연결 끊김도 각각 확인한다. 한 카메라의 미감지/timeout이 다른 카메라의 유효한 빨간불을 끄면 안 된다.

현재 API가 제공하는 레벨별 존 ID는 다음 읽기 명령으로도 확인할 수 있다.

```bash
curl -fsS 'http://127.0.0.1:8000/api/session?lv=4' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["artZones"]["webcam"])'
```

## 검증 범위

자동 검증은 실제 카메라·로봇 없이 원본 메시지 콜백, 시간 만료, 게임 스냅샷과 프런트엔드 상태/재질을 검사한다. mock 감지는 명시적 debug 입력으로만 전달되며 실물 모드에 주입할 수 없다. 바닥 부채꼴과 펌킨의 화면상 겹침은 어느 모드에서도 실제 감지의 대체 입력이 아니다.

2026-10-14 읽기 전용 ROS 그래프 확인에서 현재 세션(ROS_DOMAIN_ID=2, `rmw_fastrtps_cpp`)은 `/parameter_events`와 `/rosout`만 보였다. 웹캠 토픽의 실제 수신, 현장의 remapping, 카메라별 영상 인식 및 네트워크 지연은 확인하지 못했다. 카메라와 화면 존의 대응은 사용자 확인을 반영했지만, 실제 수신 성공을 확인했다는 뜻은 아니다.

실행한 검증:

```bash
source ros2_ws/install/local_setup.bash
ROS_LOG_DIR=/tmp/tob-webcam-test-logs /home/may/venvs/rokey_venv/bin/python3 -m pytest -q backend/test
npm --prefix frontend test
npm --prefix frontend run build
git diff --check
```

- 백엔드 전체 184개 통과. 기존 FastAPI/httpx 사용 중단 예정 경고 1개.
- 프런트엔드 테스트 파일 13개 통과, production build 성공. 기존 500kB 청크 경고만 남음.
- ROS 콜백 검증은 설치된 메시지 타입과 node stub으로 실행했으며 실제 노드를 시작하지 않음.
- 기존 mock HTTP 테스트는 샌드박스 로컬 통신 제한에서 멈춰 제한 밖에서 다시 실행했고 통과함. ROS 로그는 `/tmp`로 지정함.
- 오프라인 브라우저: Lv3 위에서 보기와 Lv5 사선 화면에서 오른쪽 감지/해제 확인. 왼쪽 화면 영역은 그대로이고 해제 후 최초 화면과 픽셀이 일치함. 브라우저 오류, API 및 게임 WebSocket 요청 모두 0건.
- 화면과 기록: `artifacts/art-preview/webcam-detection/`의 `level3-topdown-{idle,right-detected,restored}.png`, `level5-overview-{idle,right-detected,restored}.png`, `report.json`. 이 캡처는 실제 카메라 수신이 아닌 오프라인 UI 검증임.

## 변경 파일

- `backend/app/bridge/base.py`, `ros_bridge.py`, 새 `webcam_observations.py`: 읽기 인터페이스, 원본 감지 구독, 카메라별 유효성/만료 캐시.
- `backend/app/game.py`, `ws_game.py`: 현재 레벨 ID 검증, 경계 초기화, 효과 정책, HUD 동기화 및 재접속 스냅샷.
- `backend/config/robot.yaml`, `robot_sim.yaml`: 사용자 확인 매핑과 시뮬레이션 기본 비활성 설정.
- `frontend/src/game/engine.js`, `interactionModels.js`: 연결 종료 시 웹캠 경고 해제, 독립된 부채꼴 재질 상태.
- 새 `backend/test/test_webcam_observations.py`, `test_webcam_ros_bridge.py`, `test_webcam_ui.py`: 캐시·콜백·게임/WS 경로 검증.
- `backend/test/test_level3_interactions.py`: 기존 콜백 테스트 fixture를 실제 Bridge 인스턴스로 조정(노드 초기화 없이 실행).
- `frontend/test/game-engine.test.js`, `interaction-models.test.js`: 재접속 시 다른 상태 보존 및 테마별 독립 감지/복원 검증.
- `docs/WEBCAM-UI.md`: 설정·전달 경로·검증 및 실물 확인 안내.
