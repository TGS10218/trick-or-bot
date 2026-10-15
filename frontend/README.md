# Trick or Bot — React UI

실행 방법·로봇 연결은 저장소 루트 [README.md](../README.md)를 참고하세요.

```bash
npm ci
npm run dev       # 게임 서버 :8000 → Vite :5173
npm run build     # dist/를 기존 게임 서버가 제공
```

현재 개발 PC의 Node.js/npm은 `~/.local/bin`에 연결되어 있습니다. 이미 열려 있던 터미널에서 `npm: command not found`가 나오면 `export PATH="$HOME/.local/bin:$PATH"`를 한 번 실행하세요. 새 Bash 터미널에는 자동 적용됩니다. Python 가상환경은 그대로 사용해도 됩니다.

## 디렉터리 구조와 파일별 기능

브라우저에서 보이는 모든 화면을 만드는 **React 18 + Vite 5 + Three.js(3D 쿼터뷰)** 앱입니다.
**게임 판정은 하지 않습니다.** 서버(`backend/`)가 알려 주는 값(위치·사탕·HUD·아이템·타이머)을 그리고, 키 입력만 서버로 보냅니다. 각 소스 파일 맨 위의 주석에도 그 파일의 기능을 적어 두었습니다.

```
frontend/
├─ index.html            React 앱 진입 HTML
├─ vite.config.js        개발 서버 프록시(/api, /ws → :8000), 아트 미리보기 JSON 제공
├─ package.json          의존성과 npm 스크립트 (dev, build, test, art:prepare, art:dev)
├─ package-lock.json     의존성 고정
├─ assets/source/        디자인 원본(.ai): 로고, 게임물 내용정보, 등급 표시
├─ public/assets/        그대로 서비스되는 정적 파일: 3D 모델, 로고, 등급 이미지, 소리
├─ src/                  앱 소스
└─ test/                 node:test 단위 테스트 (npm test)
```

### 화면 흐름 (`src/App.jsx`)

`intro`(로고) → `warning`(등급 안내) → `title`(시작 메뉴·관리자 로그인) → `home`(레벨 선택) → `player`(플레이 또는 관전) → `leaderboard`(순위).
관리자로 로그인하면 상단바로 `home`·`player`·`admin`(로봇 제어)을 오갈 수 있습니다.

### 서버와의 연결

| 대상 | 쓰는 곳 | 용도 |
| --- | --- | --- |
| `GET /api/levels` | `HomePage` | 시작 가능한 레벨 목록 |
| `GET /api/session?lv=` | `engine.js`, `AdminMinimap` | 레벨 설정·지도·카메라 파라미터(시작 시 1회) |
| `GET /api/game` | `App` | 다른 화면이 플레이 중이면 관전으로 진입 |
| `POST /api/game/reset` | `engine.js` | 판 초기화 |
| `POST /api/records`, `GET /api/leaderboard` | `PlayerPage`, `LeaderboardPage` | 클리어 기록 저장·순위 |
| `POST /api/admin/login`, `/logout` | `GameMenus`, `App` | 관리자 로그인·로그아웃 |
| `POST /api/debug/*` | `PlayerPage` | mock 전용 HUD·웹캠 미리보기 버튼 |
| `/ws/game` | `engine.js` | 게임 상태·HUD·아이템·위치 수신, 키·시작·일시정지·아이템 사용(`use`) 송신 |
| `/ws/video` | `engine.js`, `useVideoFeed.js` | 로봇 카메라 영상(44바이트 헤더 + JPEG) |
| `/ws/admin` | `AdminPage` | 관리자 로봇 제어 |

### `src/` 루트

| 파일 | 기능 |
| --- | --- |
| `main.jsx` | 앱 시작점. 개발 모드의 `?artPreview`는 아트 미리보기, 그 외에는 `App`을 그림 |
| `App.jsx` | 최상위 화면 전환, 관리자 로그인 상태·상단바, 로비 배경음 |
| `styles.css` | 전역 기본 스타일과 홈·관리자 공통 레이아웃 |
| `title.css` | 인트로·등급 안내·타이틀 화면, 관리자 로그인·상단바 스타일 |

### `src/pages/` — 화면 단위

| 파일 | 기능 |
| --- | --- |
| `HomePage.jsx` | 레벨 선택. 서버에 설정이 있는 레벨만 시작 가능 |
| `PlayerPage.jsx` | 플레이어 게임 화면. `GameEngine`을 만들어 쿼터뷰·1인칭 영상·HUD·미니맵·소리·일시정지/결과 오버레이를 조립 |
| `LeaderboardPage.jsx` | 클리어 기록 순위, 방금 저장한 기록 강조 |
| `AdminPage.jsx` | 관리자 로봇 제어: 상태 수신, 도킹·언도킹, 한 대씩 강제 회수, 비상 정지, 영상·미니맵 |

### `src/components/`, `src/admin/`, `src/data/`

| 파일 | 기능 |
| --- | --- |
| `components/Panel.jsx` | 제목이 있는 공통 패널 |
| `components/GameMenus.jsx` · `GameMenus.css` | 타이틀 화면 오른쪽 메뉴: 공지, 설정(언어·사운드·그래픽), 관리자 로그인 |
| `admin/RobotFeed.jsx` | 관리자 화면의 로봇 카메라 패널 |
| `admin/AdminMinimap.jsx` | 관리자용 탑뷰 미니맵(사탕·탈출문·두 로봇의 위치와 방향) |
| `data/levels.js` | 레벨 선택용 이름 표. 실제 이름·시간·가용 여부는 `/api/levels`가 정함 |

### `src/game/` — 게임 화면의 핵심

**엔진·통신**

| 파일 | 기능 |
| --- | --- |
| `engine.js` | `GameEngine`: WebSocket 연결, 서버 메시지 정리, 키·게임패드 입력 전송(이동 WASD, 아이템 1 모래시계·2 망토), 1인칭 영상 위 AR 표시, 미니맵 |
| `useVideoFeed.js` | `/ws/video` 프레임을 받아 `ImageBitmap`으로 넘기는 React 훅 |
| `poseInterpolation.js` | 화면에 그려지는 캐릭터가 끊기지 않게 움직이도록 5 Hz로 오는 포즈를 60 FPS로 보간(정지하면 외삽하지 않음) |
| `treatZone.js` | 서버의 트릿존 단계 변화를 소리 등 이벤트로 바꾸는 추적기 |

**HUD·UI**

| 파일 | 기능 |
| --- | --- |
| `Hud.jsx` | 하트·추적·두근두근·CCTV 상태 바, **모래시계(1)·망토(2) 아이템 칸**, 의심 게이지, 피격·추격 연출 |
| `itemIcon.js` | 아이템 칸 아이콘. 맵 위 3D 모델을 한 번 찍어 이미지로 만듦 |
| `game.css` | 플레이 화면 스타일(`pr-` 접두사) |
| `audio.js` | 효과음·목소리·배경음(mp3)과 합성음을 Web Audio로 재생, 음량·음소거 |

**3D 쿼터뷰 장면**

| 파일 | 기능 |
| --- | --- |
| `QuarterView.jsx` | Three.js 렌더러. 지도·사탕·문·캐릭터·트릿 집·아이템을 그리고 서버 상태를 반영 |
| `quarterProjection.js` | ROS 지도 좌표 ↔ Three.js 좌표 변환 |
| `levelThemes.js` | 레벨 1~5 시각 테마(이름·색·장식 스타일) |
| `sceneResources.js` | 3D 장면을 치울 때 그래픽 메모리를 깨끗이 돌려주는 청소 함수: 장면 정리 시 지오메트리·재질·텍스처를 한 번씩만 해제 |
| `candyEffects.js` | 사탕 바닥 빛·반짝임 효과 |
| `exitModel.js` | 탈출문 3D 모델 |

**캐릭터 모델·애니메이션**

| 파일 | 기능 |
| --- | --- |
| `characterModels.js` | 펌킨·부우 모델을 장면마다 만들어 묶음 |
| `pumpkinModel.js` · `booModel.js` | 캐릭터 하나 (GLB 모델) 로드와 크기·바닥 높이 맞춤 |
| `PumpkinAnimationController.js` | 펌킨 애니메이션 클립(대기·걷기·획득·피격 등) 컨트롤러 |
| `pumpkinPlayback.js` | 펌킨이 어떤 동작을 틀지 고름: 엔진의 펌킨 이벤트를 한 번씩만 소비해 재생할 클립 선택 |
| `booAnimation.js` | 부우 클립(IDLE·PATROL·SUSPECT·CHASE·SEARCH)을 HUD 상태에 맞춰 재생 |
| `pumpkinCloak.js` | 망토 효과 중 펌킨을 반투명하게 페이드 |

**환경(지도·바깥·상호작용)**

| 파일 | 기능 |
| --- | --- |
| `createMapEnvironment.js` | 점유 격자(PGM)에서 벽을 뽑아 3D 벽·바닥 생성 |
| `createExteriorEnvironment.js` | 맵 바깥 마을·숲 장식과 바닥 배치 |
| `exteriorLayout.js` | 바깥 장식 배치 계획(지도 영역과 기능 오브젝트 자리 보호) |
| `exteriorModels.js` | 바깥 장식 모델(집·나무 등) |
| `createInteractionEnvironment.js` | 트릿 집·웹캠 파수꾼·아이템을 서버 상태에 맞춰 표시(판정 없음) |
| `interactionModels.js` | 트릿 집·파수꾼·모래시계·망토의 절차적 3D 모델 |

**1인칭 영상 위 계산·그림**

| 파일 | 기능 |
| --- | --- |
| `geometry.js` | 지도 ↔ 카메라 ↔ 화면 좌표 계산과 가림 판정 |
| `sprites.js` | 영상 위에 그리는 사탕·탈출문 스프라이트 |

**아트 미리보기(개발용, 로봇·서버 연결 없음)**

| 파일 | 기능 |
| --- | --- |
| `ArtPreview.jsx` · `artPreview.css` | 레벨별 3D 아트 점검 화면(`?artPreview`) |
| `ArtPropPreview.jsx` · `artPropPreview.css` | 집·파수꾼·모래시계·망토 개체 샘플 전시 |
| `QuarterDemo.jsx` | 호환용 진입점(`ArtPreview`를 그대로 내보냄) |

### `public/assets/` — 정적 파일

| 경로 | 내용 |
| --- | --- |
| `models/` | `pumpkin_witch.glb`(펌킨), `boo_plush_ghost_animated_v3.glb`(부우, 애니메이션 포함), `plush_candy.glb`(사탕). (`boo_plush.glb`는 이전 정적 모델로, 현재 `boo_plush_ghost_animated_v3.glb`로 대체되어 `src`에서 참조하지 않음) |
| `backgrounds/` | `mansion.png`: 저택 배경 |
| `logo/` | 게임 로고(PNG·SVG) |
| `rating/` | 등급 안내 이미지(전체이용가·공포·시험용). `violence.png`는 `src`에서 참조하지 않음 |
| `sounds/bgm/` | 배경음 7곡과 반복 구간 표 `loops.json` |
| `sounds/sfx/` | 효과음 20개(사탕·아이템·모래시계·트릿·추격·종료 등) |
| `sounds/voice/` | 부우·펌킨 목소리 32개(묶음별 번호 파일) |
| `sounds/CREDITS.md` | 음원 출처와 라이선스 |

### `test/` — 단위 테스트 (`npm test`)

브라우저 없이 = 백엔드 상에서 코드로의 단위 테스트 전용 코드: `node --test`로 실행합니다.

| 파일 | 기능 |
| --- | --- |
| `game-engine.test.js` | 서버 메시지 처리: 일시정지, HUD, 펌킨 걸음, 아이템 키 1·2, 토스트 |
| `audio.test.js` | 소리 재생 시점, 한 번에 한 곡, 음소거 |
| `pose-interpolation.test.js` | 포즈 보간의 연속성·정지·회전 처리 |
| `treat-zone.test.js` | 트릿존 단계별 소리와 재접속 시 반복 방지 |
| `pumpkin-animation.test.js` · `pumpkin-playback.test.js` · `pumpkin-cloak.test.js` | 펌킨 클립 전환, 이벤트 한 번씩 재생, 망토 페이드 |
| `boo-model.test.js` | 부우 클립 전환과 장면 복제 |
| `interaction-models.test.js` · `interaction-environment.test.js` | 트릿 집·파수꾼·아이템 모델과 서버 상태 반영 |
| `map-environment.test.js` | 실제 지도의 벽·통로 보존 |
| `exterior-layout.test.js` · `exterior-environment.test.js` | 바깥 장식이 지도·시야를 침범하지 않는지 |

## 다섯 테마와 공통 설정

실제 플레이 화면 `PlayerPage`는 서버의 `session.lv`에 따라 `QuarterView`의 테마를 선택합니다.

| 레벨 | 기존 게임 이름 | 외형 | 제한 시간 |
| --- | --- | --- | --- |
| 1 | 첫 번째 밤 | 호박 울타리·수확 상자·천 깃발 | 240초 |
| 2 | 둘레길 | 둥근 묘비·잠든 유령 | 210초 |
| 3 | 멈춰 보기 | 청록 실타래·황동 시계·거미 | 180초 |
| 4 | 예측 불가 | 이끼 정원 상자·반점 버섯 | 150초 |
| 5 | 최후의 밤 | 남색·아이보리 쿠션·별과 달 자수 | 120초 |

기본 탈출 규칙은 **모든 사탕 획득 + 모든 트릿존 완료** 입니다. 레벨 4·5는 트릿존이 두 곳이며 각각 완료해야 합니다. 트릿존이 없는 레벨에서는 사탕을 모두 모으면 탈출할 수 있습니다. 탈출 가능 상태에서 기존 탈출존 안에 있으면 서버가 즉시 성공을 판정하며 문 애니메이션이나 추가 대기는 요구하지 않습니다. 게임 이름·시간·탈출 조건은 테마 파일에서 정하지 않으며, 레벨 선택 화면의 시간은 `/api/levels`에서 가져옵니다.

- `backend/config/levelN.yaml`의 `level_config_path`와 `map_yaml`은 해당 표시 설정 파일의 **부모 디렉터리** 기준입니다.
- `ros2_ws/src/tob_game/config/levels/level2.yaml`~`level4.yaml`은 `extends: level1.yaml`로 공통 규칙·배치를 상속합니다. `level5.yaml`은 최신 왼쪽 집·패드와 두 웹캠을 보존하기 위해 `level4.yaml`을 상속하고, 사탕·아이템 목록은 레벨 5 설정으로 교체합니다. 여기서도 `extends`는 해당 YAML의 부모 기준입니다. 순환 참조와 요청 레벨 불일치를 거절합니다.
- 벽은 동일한 `backend/maps/holloween_pumpkin.yaml`과 PGM에서 읽습니다. 현재 원점 회전은 0이며 기존 `quarterProjection.js`를 그대로 사용합니다.

레벨 전환은 명시적인 START에서만 적용합니다. 세션 GET은 게임이나 로봇 위치를 바꾸지 않습니다. 진행·일시정지 중 다른 레벨 START는 거절합니다. mock은 수락된 START에서 설정을 바꾸고, 실물 모드는 ROS GameManager가 검증한 `GameState.level`을 받은 뒤 화면에 반영합니다.

신규 회차 연결 계약:

- `POST /api/game/start?lv=N`, WebSocket `{t: 'start', lv: N}`.
- 회차 상태 메시지 `st`, `cds`, `cd`, `tzs`, `tz`, `gt`, `hud`, `hit`, `interactions`에 `lv`가 있습니다. 다른 레벨의 메시지는 현재 화면의 상태를 덮어쓰지 않습니다. `st`와 `interactions`의 `round`로 회차를 구분합니다.
- `tzs`·`tz`는 서버가 완료한 트릿존을 알립니다. `interactions`는 같은 서버 진행값으로 세 램프·완료 창문·아이템 획득·모래시계·망토 효과를 표시합니다. 재연결 시 기존 완료 상태의 소리와 축하 효과를 다시 재생하지 않습니다.
- 먹어 둔 모래시계·투명망토는 `interactions.items[].held`(종류는 `items[].kind`)로 알려 줍니다. 숫자 1 키(`Digit1`/`Numpad1`)는 모래시계를, 2 키(`Digit2`/`Numpad2`)는 투명망토를 보유 중이고 같은 효과 중이 아닐 때만 `{t: 'use', item: 'hourglass' | 'cloak'}`로 요청하며(`item`이 없으면 모래시계), 사용 여부는 서버(game_manager)가 판정합니다. 두 아이템 모두 먹기만 해서는 효과가 시작하지 않고, 왼쪽 아래 상태 바 오른쪽의 고정된 칸 두 개(왼쪽 모래시계 1번, 오른쪽 망토 2번)에 보관됩니다. 아직 못 먹은 칸은 흐린 빈 칸으로 보입니다.
- `st.s: 'paused'`와 `st.el`로 서버 경과시간에서 타이머를 멈춥니다. 모래시계 효과 중에는 `st.s: 'run'`을 유지하고 `st.frozen`·`st.el`로 카운트다운만 멈추므로 펌킨 조작은 계속됩니다.
- EXIT의 중심과 반경은 `session.gate.x/y/zoneR` 그대로입니다. `yaw`는 문 외형만 회전시킵니다. `gt.op != null`일 때 초록색이며, 사탕 개수나 문 애니메이션으로 성공을 별도 판정하지 않습니다.

실물에 적용하려면 회차를 종료한 뒤 변경된 백엔드와 `tob_interfaces`·`tob_game`·`tob_control` 소스 및 공통 YAML을 함께 빌드/재시작하세요. 확장된 `GameState`에는 트릿 진행·아이템 획득·Boo 정지 상태가 포함됩니다. 설치된 `share`의 예전 YAML을 별도 원본으로 편집하지 않습니다. 검증은 mock과 ROS 메서드 테스트로 진행했으며 실물 로봇을 실행하지 않았습니다.

레벨 5의 고정 배치 비교, 아이템 좌표와 검증 기록은 [LEVEL5-IMPLEMENTATION.txt](../docs/art-reference/LEVEL5-IMPLEMENTATION.txt)에 정리했습니다.

## 로봇에 연결하지 않는 아트 미리보기

Python의 PyYAML과 Node/npm이 필요합니다. 백엔드 제어 서버를 켜지 않아도 됩니다.

```bash
cd frontend
npm run art:dev
# http://127.0.0.1:5173/?artPreview&theme=1
```

이미 Vite를 실행 중이라면 `npm run art:prepare` 후 위 URL을 여세요. `?demo`도 이 안전한 미리보기로 연결됩니다. 게임 제어 소켓을 열던 예전 데모를 대체합니다.

- 실제 로더와 세션 직렬화 함수로 `frontend/.art-preview/session.json`을 생성합니다. 공통 YAML을 수정했다면 다시 생성하세요.
- 다섯 실제 레벨의 스냅샷을 같은 카메라 위치에서 비교합니다. 카메라를 실제 플레이 시점으로 바꿀 수 있습니다.
- 수집 체크박스는 해당 사탕 ID와 바닥 후광을 함께 숨깁니다. EXIT 상태 체크박스는 별개입니다. 미리보기는 게임 결과를 계산하지 않습니다.
- 미리보기는 `/api` 요청·게임 WebSocket·이동 키 처리가 없습니다. Vite 개발용 HMR 통신은 게임 통신과 별개입니다.
- 미리보기 컴포넌트와 생성된 JSON은 프로덕션 빌드에 포함하지 않습니다.

부우 애니메이션은 `http://127.0.0.1:5173/?artPreview&camera=follow&view=boo&booState=2`에서 확인합니다. 수동 버튼으로 `0 IDLE → 1 PATROL → 2 SUSPECT → 3 CHASE → 4 SEARCH`와 입력 없음·잘못된 입력의 IDLE 표시를 전환할 수 있습니다. `SUSPECT`는 느낌표, `SEARCH`는 물음표입니다. 방향 슬라이더와 `&booHeading=90`은 오프라인 부우의 방향만 바꾸며 지도 좌표는 그대로 유지합니다. 부우 시점은 카메라만 실제 스냅샷의 부우 위치로 이동합니다. `부우 표시`로 모델·아이콘이 함께 숨겨지는지, `장식 애니메이션 정지`로 정지·재개를 확인합니다. `표시 상태 초기화`는 IDLE·원래 방향·표시 상태로 되돌리고 새 회차로 초기화합니다. URL의 `booState=missing` 또는 `booState=invalid`로 폴백 화면도 바로 열 수 있습니다.

## 모델과 상태의 분리

- `src/game/createMapEnvironment.js`: 점유 셀을 정확히 합친 벽, 점유 영역 안에서만 파생하는 장식 기준점, 반복 메시 인스턴싱.
- `src/game/levelThemes.js`: 외형·재질·색상·조명만 관리합니다.
- `src/game/characterModels.js`: `pumpkinModel.js`는 사용자가 제공한 `/assets/models/pumpkin_witch.glb`로 펌킨을 표시합니다. 원본 재질·마녀 모자·막대사탕을 보존하고 기존 몸통 폭 0.26m와 바닥 여유 0.02m로 맞춥니다. 앞면(+Z)을 게임의 +X로 회전하며 수평 원점과 주황빛을 유지합니다. 로딩 중/실패 시 주황색 대체 모델을 표시합니다.
- `src/game/booModel.js`: `/assets/models/boo_plush_ghost_animated_v3.glb`의 전체 장면을 `SkeletonUtils.clone`으로 복제합니다. 원본 재질·꼬리·손전등을 보존하고, 새 아이콘을 제외한 중립 자세의 폭을 한 번만 측정해 이전 모델의 크기·바닥 여유를 유지합니다. 원본 앞면(+Z)을 게임의 +X로 회전하며 수평 원점은 유지합니다. 손전등 빛은 움직이는 GLB 렌즈를 따라갑니다. 로딩 중/실패 시 작은 흰색 대체 모델을 표시하고, 화면을 떠난 뒤 완료된 로드는 정리합니다.
- `src/game/booAnimation.js`: 인스턴스별 mixer와 재사용 action으로 `0=IDLE`, `1=PATROL`, `2=SUSPECT`, `3=CHASE`, `4=SEARCH`를 모두 무한 반복합니다. 클립 길이는 GLB에서 읽고 상태가 바뀔 때 0.2초 동안 혼합합니다. `SUSPECT`의 느낌표와 `SEARCH`의 물음표만 즉시 허용하고, 전용 아이콘 부모만 실제 카메라의 world 회전을 따릅니다. 모델 외부 위치·heading·가시성에는 관여하지 않습니다.
- `src/game/QuarterView.jsx`, `exitModel.js`, `candyEffects.js`: 기존 API/실시간 상태를 표시합니다. 실제 `/assets/models/plush_candy.glb`를 사용하며 본체와 별의 기존 높이를 유지해 둥실거립니다. 로딩 실패 때는 보이는 대체 모델을 사용합니다.
- `src/game/poseInterpolation.js`: 5Hz 서버 pose를 200ms 버퍼에 두고 펌킨·부우의 화면 위치와 방향을 매 프레임 보간합니다. 회전은 ±π 경계에서 짧은 방향으로 연결하고 카메라는 보간된 펌킨을 따라갑니다. 서버 좌표·미니맵·판정은 바꾸지 않습니다. 새 회차·재연결·숨김 해제·1m 초과 좌표 변경·650ms 초과 수신 공백 뒤 복귀는 즉시 동기화하며, 수신이 없을 때 마지막 좌표 밖으로 예측 이동하지 않습니다. 일시정지는 표시 위치를 유지하고 재개/카메라 보기 복귀 시 최신 위치에 동기화합니다. 오프라인 아트 미리보기의 수동 위치·방향 선택은 즉시 반영합니다.
- `src/game/sceneResources.js`: 공유된 지오메트리·재질·텍스처를 중복 없이 정리합니다. 늦게 완료된 GLB 로드도 정리합니다.
- `src/game/engine.js`: 기존 서버 통신을 담당합니다. 종료 시 재연결 예약·늦은 소켓 이벤트·영상 디코딩이 새 연결/초기화 요청을 만들지 않도록 차단합니다.

### 펌킨 애니메이션

사용자가 제공한 애니메이션 버전 `pumpkin_witch.glb`와 `PumpkinAnimationController.js`를 연결했습니다. 원본 노드 계층·표정 모프·눈물·별·발광 재질을 유지하고, 모델 내부만 움직입니다. 지도 위치·방향은 기존 서버 pose가 결정합니다. 모델별 mixer 하나를 기존 QuarterView 렌더 루프에서 갱신하며, 클립 실제 길이와 `finished` 이벤트로 단발 동작을 종료합니다.

| 클립 | 입력 | 재생 |
| --- | --- | --- |
| IDLE / WALK | 수신한 실제 위치 변화 | 반복 |
| ITEM_COLLECTED | authoritative `interactions.items[].collected`의 새 획득, 또는 보유 모래시계 소모와 `effects.boo_frozen`으로 확정된 사용 | 1회 |
| CANDY_COLLECTED | 중복 ID를 제외한 새 `cd` | 1회 |
| HIT | 새 `hit` 패킷 | 1회, 획득 동작보다 우선 |
| CLEARED / FAILED | `st.s`의 `clear` / `over` | 다음 회차까지 반복 |

첨부 컨트롤러의 이벤트 번호 0–3은 애니메이션 내부 API이며 ROS GameEvent enum으로 사용하지 않습니다. 일반 아이템은 `playItemCollected()`를 호출합니다. 모래시계 사용(`held` 감소)은 획득 애니메이션을 일으키지 않고, 즉시 사용되는 망토도 `collected`로 획득을 표시합니다. HIT 중 획득 동작은 무시하고, 첫 결과 상태는 `game.round`가 바뀌기 전까지 잠급니다.

이동 키 대신 위치 변화로 걷기를 판단합니다. 1cm 단위 pose의 떨림을 줄이기 위해 정지 기준점에서 1.5cm 이상 이동하면 시작합니다. 보통 이동에서는 400ms 동안 진전이 없으면 멈추고, 낮은 속도에서는 최근 좌표 변화 간격에 200ms를 더해 최대 1.2초까지 기다립니다. 따라서 1cm/s 이동 중 같은 좌표가 반복돼도 WALK가 중간에 IDLE로 바뀌지 않습니다. 1cm를 앞뒤로 오가는 떨림은 지속 이동으로 누적하지 않습니다. 200ms 주기 pose 자체가 650ms 넘게 없으면 별도로 표시만 IDLE로 전환합니다. 이 기준은 로봇 제어·충돌·획득·게임 결과를 바꾸지 않습니다.

첫 연결·재연결의 수집 스냅샷은 조용히 반영합니다. 수신 이벤트는 순서대로 최대 32개 보관하여 React 배치 갱신에서도 HIT 우선순위를 유지합니다. 모델 로딩·숨김·카메라 보기·일시정지 중 단발 이벤트는 소비하여 복귀 시 과거 획득을 재생하지 않습니다. 현재 이동·결과 상태는 로드 직후 적용합니다. `hit` 패킷에는 서버 이벤트 ID가 없으므로 각 수신을 새 피격으로 취급합니다.

일시정지와 카메라 보기에서는 펌킨 mixer도 멈추며, 모래시계는 기존처럼 부우만 멈춥니다. 망토는 애니메이션 중인 모델에도 기존 반투명 효과를 적용합니다. 결과 화면은 쿼터뷰와 하단 결과 안내로 춤·울음을 보여주며, 저장된 평소 보기 선택은 유지합니다.

오프라인 확인: `http://127.0.0.1:5173/?artPreview&camera=follow&pumpkinState=WALK&pumpkinHeading=-90`. 펌킨 버튼으로 7개 클립·초기화·숨김을 확인합니다. 미리보기에서는 FAILED/CLEARED 중에도 다른 클립 버튼을 누르면 샘플을 자동 초기화하고 선택한 동작으로 전환합니다. 실제 게임의 결과 잠금 규칙은 유지합니다. URL의 `pumpkinState`에 단발 클립을 지정하면 모델 로드 후 한 번 실행합니다. `npm test`는 실제 GLB의 반복·단발 종료·피격 우선순위·결과 잠금·정지/초기화·모프 복제·망토·외부 좌표 보존과 수신 어댑터를 검사합니다.

연결 검증: 전체 `npm test`와 프로덕션 빌드가 통과했습니다. 오프라인 Chrome에서 7개 클립과 망토·모래시계·정지·재진입을 확인했고, API/소켓을 fixture로 대체한 실제 PlayerPage에서도 획득·피격·결과 화면을 확인했습니다. 정지 전후 캡처는 동일했고, 카메라 보기에서 결과가 나면 저장된 보기 선택을 유지하면서 쿼터뷰로 표시했습니다. 화면과 보고서는 `artifacts/art-preview/pumpkin-animation/`에 있습니다(버전 관리 제외). 실물 로봇 이벤트 전달과 대상 기기의 FPS는 측정하지 않았습니다. 기존 큰 번들·그림자 설정 경고와 favicon 404는 남아 있습니다.

### 부우 상태 입력과 현재 연동 한계

실제 경로는 ROS `BooState.behavior`(uint8) → `backend/app/bridge/ros_bridge.py`의 `BEHAVIOR_TO_WEB` → `/ws/game`의 `{t:"hud", bs:...}` → `GameEngine.booState` → `snapshot().booState` → `PlayerPage` → `QuarterView.booState`입니다. 현재 웹 입력 `m.bs`는 소문자 문자열이며, `patrol/suspect/chase/search`를 각각 `1/2/3/4`로 해석합니다. 상태를 이동 속도·거리·감지 여부에서 추정하지 않습니다.

현재 백엔드는 ROS `IDLE`과 `PATROL`을 모두 `patrol`로 바꾸며, 입력 없음·ROS stale·게임 비진행도 `patrol`로 표시합니다. **이 구분은 웹에 도착하기 전에 사라지므로 실시간 IDLE/PATROL 및 ROS stale의 정확한 구분은 아직 불가능합니다.** 이를 해결하려면 기존 백엔드 계약에 원본 behavior와 유효 여부가 필요합니다. 이번 작업에서는 백엔드·ROS를 변경하지 않았습니다. 프런트엔드는 HUD 미수신·잘못된 문자열·WebSocket 연결 끊김에서 표시만 IDLE로 폴백하며 별도 타임아웃을 만들지 않습니다. 숫자 enum `0`의 IDLE 재생은 오프라인 미리보기와 모델 API에서 검증합니다.

회차는 `game.round`로 재생을 초기화합니다. 게임 일시정지·카메라 보기에서는 기존 화면 정지 정책을 따르고, 모래시계 효과에서는 부우 mixer만 멈춥니다. 결과 화면의 쿼터뷰에서는 부우도 계속 표시합니다. `npm test`에서 실제 GLB의 반복·전환·스킨 복제·아이콘 방향·자원 정리와 실제 HUD 패킷 순서를 검사합니다. 이미지 텍스처와 화면 외형은 브라우저 미리보기에서 확인해야 합니다. 별도 lint/typecheck 스크립트는 없습니다.

v3 연결 검증: 전체 Node 테스트와 `npm run build`를 통과했습니다. 오프라인 Chrome에서 다섯 클립의 화면, 느낌표·물음표와 앞·옆·뒤 방향, 숨김, 일시정지, 초기화·재진입을 확인했습니다. 부우 관련 로딩·애니메이션 오류와 JavaScript 예외는 없었습니다. 기존 그림자 옵션의 `PCFSoftShadowMap` 대체 경고와 favicon 404는 남아 있습니다. 실물 ROS 상태 전환·통신 단절은 실행하지 않았으며, 앞서 설명한 백엔드 정보 손실은 이 프런트엔드 검증으로 해결되지 않습니다.

첨부 도면과 PGM은 큰 통로 형태와 일곱 장애물 영역이 대응합니다. 실제 PGM의 위/오른쪽 벽은 기울고 경계가 들쭉날쭉하며, 상단 큰 장애물·중앙 오른쪽 연결 장애물·하단 장애물 등의 안쪽에는 비점유 칸이 있습니다. 도면을 따라 벽을 직선화하거나 내부를 임의로 채우지 않았습니다. 모든 장식의 전체 바닥 투영 범위가 점유 영역 안에 들어가는지 테스트합니다. 현재 맵의 점유 셀 1,344개는 141개 직사각형으로 합쳐집니다.

## 맵 바깥 마을과 숲

`createExteriorEnvironment.js`가 `QuarterView`의 공통 맵과 별개인 환경 그룹을 생성합니다. `exteriorLayout.js`는 **PGM 전체 사각 경계**를 보호합니다. 실제 울타리의 들쭉날쭉한 형태나 안쪽 빈 셀을 외곽으로 추정하지 않으며, 장식 전체의 회전 후 바닥 범위까지 경계 밖에 둡니다. 플레이 맵·YAML·카메라 FOV·추적 오프셋을 변경하지 않았습니다.

- 벽 밖 가까운 곳: 낮은 덤불·이끼·돌·작은 테마 소품. 카메라가 있는 남쪽과 아래 모서리의 2.8m 벨트에서는 장식 높이를 0.35m 이하로 제한합니다.
- 중간 거리: 집·등불·덤불·나무를 묶은 작은 마을. 위치·방향·크기를 결정적인 난수로 변화시켜 재진입 시 배경이 이동하지 않습니다.
- 먼 거리: 두 겹의 단순한 지붕·나무 실루엣. 외곽 재질에만 거리별 안개 색을 섞으며, 플레이 맵·아이템·HUD에 전역 안개나 블러를 적용하지 않습니다.
- 외곽 땅은 기존 바닥과 동일한 텍스처 크기·위상을 이어 사용합니다. 실제 카메라의 네 모서리 광선으로 필요한 지면 범위를 계산해 늘리므로 세로/일반/32:9 화면과 전체 맵 보기에서도 직선 끝이 다시 드러나지 않습니다.

`exteriorModels.js`는 공유 메시·재질로 다섯 테마를 만듭니다. 호박 가판대와 차양, 묘지 관리인의 집과 졸린 묘비, 청록 공방과 실타래·톱니·실 거미줄, 버섯집과 뿌리, 담요 지붕과 별·달 쿠션이 각각 들어갑니다. 신규 GLB나 레퍼런스 PNG를 배경판으로 사용하지 않습니다. 추가 에셋은 필요 없습니다.

색·외곽 간격·안개·창문 발광은 `levelThemes.js`의 `exterior`에 있습니다. 창문과 등불은 자체 발광 재질이며 실제 광원/그림자 광원을 추가하지 않습니다. 외곽 모델은 그림자를 드리우지 않으므로 플레이 구역의 조명과 부우의 시야 표현을 바꾸지 않습니다. 현재 맵에 308개 장식을 만들며 레벨 3은 33개 인스턴스 배치와 지면 1개로 렌더링합니다. 레벨 교체 시 기존 장면의 공유 자원을 한 번씩 정리합니다.

레벨 2·3·4에는 서버 트릿 진행을 표시하는 트릿하우스와 웹캠 파수꾼을 배치했습니다. `createInteractionEnvironment.js`가 집·발판·받침·부채꼴의 실제 메시 범위를 외곽 배경 제외 목록에 넘깁니다. EXIT 영역도 예약합니다. 실제 외부 웹캠 인식·Boo 추적 연결은 아직 없으며(`cctv: []`, `tracking: 'unlinked'`), 감지 외형은 명시적인 mock 입력으로 확인합니다. 일반 배경 집에는 세 지붕 램프·파란 패드·상호작용 표식을 붙이지 않습니다.

레벨 3 탈출존 주변 미리보기:

`http://127.0.0.1:5173/?artPreview&theme=3&camera=follow&view=exit`

`미리보기 위치`는 실제 YAML의 시작점·탈출존·트릿존·웹캠·모래시계 배치를 기준으로 카메라만 조정하며 로봇에 위치를 전송하지 않습니다. 외곽 배경 검증 캡처는 `artifacts/art-preview/exterior/`에 있습니다. 첨부 화면의 표시 좌표(-4.58, -1.74), 1838×934 크기, 기존 추적 카메라로 전후 화면을 재현했습니다. 5개 추가 가장자리 위치와 다섯 테마의 전체 맵/탈출구 화면을 확인했습니다. 외곽 장식의 광선 가림 검사에서 펌킨·EXIT·사탕·부우까지의 시야에 교차가 없었습니다. 기존 벽에 의한 가림은 그대로 유지합니다.

실물 로봇/제어 서버를 사용하지 않았습니다. 브라우저 검증은 실제 PlayerPage와 로컬에서 대체한 API/소켓을 사용했으며, 실제 장치 FPS나 로봇 주행은 측정하지 않았습니다. 소프트웨어 렌더러의 해당 탈출구 화면에서 호출 수는 31→65, 삼각형 수는 약 33만→72만이었습니다(사탕 GLB 포함). 외곽 구조 변경 후에도 기존 큰 번들 경고는 남습니다.

## 미연결 개체 샘플

`개체 샘플` 탭은 실제 게임과 분리된 절차적 3D 모델 전시입니다. 이 탭의 수동 조작은 실제 레벨의 서버 트릿 진행이나 모래시계·망토 획득을 실행하지 않습니다.

- 트릿하우스는 정확히 세 램프, 완료 창문, 원점에 놓인 별도의 파란 패드를 갖습니다. 단계는 버튼으로 명시하며 2→3에서 기존 빵빠레를 한 번 재생합니다. 시간/성공 규칙은 없습니다.
- 파수꾼·부채꼴은 전시용 크기와 수동 감지 외형입니다. 실제 감시 구역이나 AR 카메라 데이터로 간주하지 않습니다.
- 이 전시의 모래시계·망토는 표시/숨김만 지원합니다. 레벨 3 실제 게임에는 모래시계 1개, 레벨 4에는 모래시계와 망토가 각각 1개 있습니다.
- `interactionModels.js`의 입력은 아트 인터페이스입니다. `createInteractionEnvironment.js`는 정적 세션의 `artZones`·`items`와 실시간 `interactions`를 연결합니다. 모델은 체류·획득·감지·탈출을 판정하지 않습니다.

## 레벨 2 집·파수꾼 배치와 서버 진행

게임은 공통 YAML의 기존 4초 트릿 체류 규칙을 서버에서 계산합니다. 누적 1333/2666/4000ms에서 램프가 차례로 켜지고, 완료하면 창문과 축하 연출·완료 소리가 한 번 재생됩니다. 존 밖에서는 누적을 보존하고 PAUSED에서는 진행을 멈춥니다. 완료는 회차당 한 번이며 새 보상을 만들지 않습니다. 기존 사탕 ID/좌표, 210초 제한시간과 지도 원점·점유 데이터·추적 카메라를 유지하고, 탈출은 사용자가 확정한 모든 사탕 + 모든 트릿존 완료 조건을 따릅니다.

좌표 원본은 `backend/config/level2.yaml`의 `level_config_path`가 가리키는 `ros2_ws/src/tob_game/config/levels/level2.yaml`입니다. `layout.art_zones` → 공통 로더 검증 → `backend/app/levels.py` → `/api/session.artZones` → `QuarterView` 순서로 전달합니다. 지도 참조 `map_yaml`과 레벨 참조는 표시 설정 파일의 부모 디렉터리 기준입니다. 새 정적 설정을 실제 세션에 반영하려면 백엔드를 재시작하세요.

트릿 대사·HUD 기능 병합 후에는 사용자 로컬 브랜치의 발판 중심 (-1.290,-1.539)과 반경 0.30m를 공통 기준으로 사용합니다. `layout.treat_zones[0]`에서 `level2_treat_position`·`level2_treat_radius` YAML 앵커를 정의하고, `layout.art_zones.treat[0]`는 이 값을 참조합니다. 상대 브랜치의 (-1.25,-1.44)는 사용하지 않습니다. 기존 대사 시간 4초는 유지합니다.

| 원본 키 | 지도 기준 값 | 의미 |
| --- | --- | --- |
| `layout.art_zones.treat[0].position` | x=-1.290, y=-1.539 | 실제 PGM 자유 셀 [104,74]의 파란 발판 중심 |
| `layout.art_zones.treat[0].radius_m` | 0.30m | `layout.treat_zones`의 판정 반경과 동일한 값을 참조한 표시 반경 |
| `layout.art_zones.webcam[0].position` | x=-4.140, y=1.311 | 왼쪽 꺾이는 턱 바깥 셀 [47,17]의 받침 기준점 |
| `yaw_rad`, `range_m`, `fov_rad` | -π/4, 1.8m, 25π/180 | 중앙 통로를 향한 전체 폭 25° 부채꼴 외형, 웹캠 보정·인식 범위 아님 |

PGM은 93×121, 해상도 0.05m, 원점 (-5.015,-2.364,0)입니다. 이미지를 비례 환산하지 않고 지도 셀과 실제 점유 경계를 대조했습니다. 발판 전체는 알려진 빈 공간이며 점유 셀까지 가장자리 여유가 최소 0.075m입니다. 기존 mock의 전방 충돌 사각형으로 시작점에서 7.55m 접근 경로를 확인했습니다. 이 검사는 실물 주행/회전 검증을 대신하지 않습니다.

집의 위치는 `levelThemes.js`의 `interactions.treat.houseOffset=[0.63,0]`에서 파생됩니다. 지도 중심은 (-0.660,-1.539), 크기 배율 0.60이며 문은 발판 쪽인 서쪽을 향합니다. 문 중심은 (-0.9036,-1.599)이고 발판에서 문까지 실제 점유 셀이 없습니다. 낮은 울타리는 두 오브젝트의 남쪽에만 있고 높이 0.12m입니다. 이 값은 모델 내부 외형 설정이며 새 충돌체가 아닙니다. 파수꾼은 둥근 보라색 까마귀·쌍안경·작은 종으로 만들었습니다. 추가 GLB나 이미지 에셋은 필요 없습니다.

```bash
cd frontend
npm run art:dev
# 전체: http://127.0.0.1:5173/?artPreview&theme=2
# 발판 확대: http://127.0.0.1:5173/?artPreview&theme=2&camera=follow&view=treat
# 받침 확대: http://127.0.0.1:5173/?artPreview&theme=2&camera=follow&view=webcam
```

아트 미리보기의 좌표 마커·단계 버튼·감지 반응 샘플은 게임/로봇에 연결되지 않습니다. 0→1→2→3 버튼으로 램프 수와 완료 창문을 확인하며, 3단계로 바뀌는 클릭에서만 기존 빵빠레를 재생합니다. 같은 3단계 버튼 재클릭/반복 렌더링에서는 재생하지 않습니다. 웹캠 체크박스는 외형 반응 샘플이며 실제 인식이나 부우의 목표 위치를 만들지 않습니다.

`python3 backend/tools/verify_level2_zones.py`로 점유 지도 검증을 재현합니다. 결과와 브라우저 캡처는 `artifacts/level2-zones/`에 있습니다. 전체 화면, 발판 0~3단계, 파수꾼 기본/반응 샘플, 레벨 1→2 전환을 확인했고 브라우저 오류와 게임 API/소켓 요청은 없었습니다. 실제 웹캠·로봇 이동은 이번 디자인 작업의 검증 대상이 아닙니다.

## 레벨 3 거미의 시계공방

레벨 2에서 확정한 트릿 발판·집과 왼쪽 웹캠 위치를 그대로 사용합니다. 집 오른쪽 바깥에 두 번째 거미 파수꾼을 추가했으며 두 부채꼴 모두 바닥 평면 기준 **전체 폭 25°**, 중심 방향 양쪽으로 12.5°입니다. 두 웹캠 ID의 감지 표시를 독립적으로 관리합니다. 트릿 단계와 탈출 조건은 위의 서버 규칙을 공유합니다.

공통 YAML의 모래시계 1개는 회차당 한 번 획득하며, 먹으면 보유 상태가 되고 **숫자 1 키로 사용하면 그때부터 남은 시간과 Boo를 10초 동안 정지**시킵니다. 효과 중·일시정지·관전·종료 후의 1 키는 무시하고, 쓰지 않은 채 회차가 끝나면 사라집니다. 제한시간을 더하는 효과가 아닙니다. 펌킨 이동·사탕 수집·트릿 진행·기존 캡처 판정은 계속되고, 사용자 PAUSED 중에는 효과의 남은 시간도 보존됩니다. 서버가 알려 준 획득 상태로 모델을 숨기고, `boo_frozen`으로 얼음 표시와 실제 Boo 컨트롤러의 Nav2 주행·회전 취소를 연결합니다. 종료·대기 상태에서 효과가 풀렸다는 이유로 Boo를 다시 움직이지 않습니다.

배치 좌표·설정 출처, ROS 메시지 재빌드와 검증 범위는 [레벨 3 구현 기록](../docs/art-reference/LEVEL3-IMPLEMENTATION.txt)을 참고하세요. 새 오른쪽 웹캠과 모래시계의 위치는 실제 PGM 격자로 검증한 제안 배치이며, 실물 정렬과 Nav2 취소 후 정지 지연은 장치에서 추가 확인해야 합니다. 외부 웹캠의 실제 인식·추적은 미연결입니다.

```text
http://127.0.0.1:5173/?artPreview&theme=3&camera=topdown
http://127.0.0.1:5173/?artPreview&theme=3&camera=follow&view=treat
```

위 아트 미리보기의 램프·웹캠·아이템·얼음 체크박스는 수동 표시만 바꿉니다. 실제 게임 API나 로봇 제어 소켓을 열지 않으며, 체류·아이템 획득 규칙은 mock 게임 또는 기록된 서버 입력으로 별도 검증합니다.

사탕과 부우는 제공된 GLB를 사용합니다. 환경과 개체 샘플은 모두 실제 입체 메시로 구성했습니다. 첨부 이미지 수준의 세밀한 모델이 필요하면 이 모델 팩토리를 정식 GLB로 교체할 수 있습니다. 사탕 원본 GLB는 약 37만 삼각형이므로 저사양 장치 최적화에는 별도 LOD 에셋이 도움이 됩니다.

## 검증

```bash
cd frontend
npm run art:prepare
npm test
npm run build
```

프런트 테스트는 다섯 테마의 동일 점유 영역·장식 돌출 방지, 수집/EXIT 판정 분리, PAUSED, 소켓 정리, 세 램프/패드/아이템 상태와 자원 정리를 검사합니다. 백엔드의 `test_shared_level.py`, `test_multilevel.py`, `test_art_preview.py`, `test_game_manager_levels.py`, `test_launch_config.py`는 경로 해석, 실제 다섯 레벨 START, 즉시 성공, 전환 거절, ROS 명령 경계와 오프라인 내보내기를 검사합니다. ROS 관련 테스트는 ROS Python/인터페이스가 준비된 환경에서 실행하세요. 실제 노드를 생성하지 않습니다.

2026-10-12 외곽 배경 작업 당시 검증: 프런트 25개, 백엔드/ROS 경계 56개 통과, 프로덕션 빌드 성공. 이후 레벨 3 검증은 위의 구현 기록에 별도로 정리합니다. 빌드에는 Three.js가 포함된 큰 번들 경고가 남습니다. Headless Chrome에서 같은 카메라의 다섯 테마, 사탕 숨김, EXIT 색상, 개체 샘플 0→3→0, 플레이 카메라와 모바일 레이아웃을 확인했습니다. 미리보기에서 게임 API/소켓 요청이 발생하지 않는 것을 확인했습니다.

실제 `PlayerPage`도 API/소켓을 오프라인 fixture로 대체해 확인했습니다. 레벨 3 선택 시 `start.lv: 3`을 전송하고, 일시정지 중 3:18을 유지하며, 서버 사탕 수집·EXIT 메시지가 3D 화면에 반영됩니다. 게임/영상 소켓은 각각 하나였고 브라우저 예외나 요청 실패는 없었습니다. 로컬 검증 캡처와 보고서는 저장소 루트의 `artifacts/art-preview/`에 있습니다(버전 관리 제외).

## 레벨 4 버섯 정원

레벨 4에는 독립적인 트릿하우스 2곳과 고양이 웹캠 파수꾼 2개가 있습니다. 기존 오른쪽 패드와 레벨 3의 최신 웹캠 배치를 유지하고 왼쪽 패드를 추가했습니다. 좌표와 집 문턱·오프셋 검증은 [배치 기록](../docs/art-reference/LEVEL4-PLACEMENT.txt)을 참고하세요.

모래시계는 0.30m 이내에서 획득하며 10초 동안 카운트다운과 부우만 멈춥니다. 망토는 0.30m 이내에서 획득해 보관했다가 2 키로 쓰면 5초 동안 펌킨을 원래 불투명도의 35%로 표시하고 부우 직접 감지·잡힘과 고정 웹캠 제보를 차단합니다. 두 효과의 시간은 독립적이며 사용자 PAUSED에서 함께 멈춥니다. 실제 고정 웹캠 인식 연결은 아직 `unlinked`이며, mock 입력과 자동 테스트로 차단 정책을 검증합니다.

`http://127.0.0.1:5173/?artPreview&theme=4`는 외형만 보여줍니다. 효과를 실제로 체험하려면 `MOCK=1` 백엔드와 일반 게임 화면에서 레벨 4를 시작하세요. [구현·상태 전달·검증 기록](../docs/art-reference/LEVEL4-IMPLEMENTATION.txt)에 실행 방법과 실물 재빌드 대상이 있습니다.

## 게임 시작 준비 설명 카드

레벨 선택은 `HomePage`이고, 설명 카드가 나오는 준비 화면은 `PlayerPage`의 `Overlay`가 `ReadyOverlay`에 기존 시작 버튼을 전달하는 단계입니다. `game.s === 'ready'`만으로 구분하지 않습니다. 연결·오류·관전·로봇 준비 상태를 확인하는 기존 `canStart`와 `armed` 분기를 사용하며, 시작 버튼 또는 기존 Enter 처리에서 `armed`가 켜지면 첫 카운트다운 숫자 전에 카드를 제거합니다. 기존 카운트다운과 `engine.sendStart()` 경로를 유지합니다. 시작 거절 후 준비 화면으로 돌아오면 카드 공개도 새로 시작합니다.

| 파일 | 수정·조정 위치 |
| --- | --- |
| [`src/game/readyCardData.js`](src/game/readyCardData.js) | 레벨별 제목·본문·안내문·대체 설명·효과 종류, 좌우 프레임·뒷면·일러스트 경로, 프레임별 정규화 안전 영역과 표시 위치 |
| [`src/game/readyCardReveal.js`](src/game/readyCardReveal.js) | 준비 화면 진입 기준 공개 대기 시간(왼쪽 1초·오른쪽 2초), 회전 시간(0.65초), 타이머 정리 |
| [`src/game/ReadyCards.jsx`](src/game/ReadyCards.jsx) | 공통 카드 합성, 이미지 실패 처리, 앞뒤 접근성, 움직임 줄이기 설정 |
| [`src/game/readyCards.css`](src/game/readyCards.css) | 3D 회전·가벼운 장식, 앞뒤 몸체 정렬, 텍스트와 카드의 반응형 배치 |
| [`src/game/RoundOverlays.jsx`](src/game/RoundOverlays.jsx) | 기존 중앙 레벨명·시작 버튼 양옆에 카드 연결 |
| [`src/game/roundOverlays.css`](src/game/roundOverlays.css) | 준비 화면의 HUD 안전 공간, 카드·중앙 버튼·하단 안내 배치와 좁은 화면 스크롤 |
| [`src/pages/PlayerPage.jsx`](src/pages/PlayerPage.jsx) | 실제 준비 화면 표시 조건, 기존 시작·Enter·카운트다운 전환 연결 |
| [`src/pages/HomePage.jsx`](src/pages/HomePage.jsx) | 선택한 레벨 이미지 사전 로딩. 카드 표시와 공개 타이머는 시작하지 않음 |
| [`test/ready-cards.test.js`](test/ready-cards.test.js) | 공개 시점·취소·이전 콜백 무효화, 레벨별 실제 PNG 패키징과 안전 영역 검증 |

좌우 공통 연결은 왼쪽 `cardframe1.png` + `left_card_back_common.png`, 오른쪽 `cardframe2.png` + `right_card_back_common.png`입니다. 레벨 N의 윗칸은 각각 `lvN_card1.png`·`lvN_card2.png`를 사용합니다. 프레임 PNG를 바탕으로 유지하고 같은 좌표계 위에 그림과 DOM 텍스트를 올립니다. 일러스트는 `contain`으로 표시하며, 누락·실패 시 다른 레벨 그림으로 대체하지 않습니다. 프레임별 안전 영역과 앞뒤 투명 여백 차이는 데이터의 비율·위치 설정으로 보정합니다.

카드의 기본 목표 폭은 540px입니다. 새로 제공된 큰 윗칸 프레임으로 교체하여 일러스트를 이전 확대 버전보다 약 2배 크게 배치하도록 안전 영역을 넓히고 내부 여백을 줄였습니다. 원본 장면은 `contain`으로 온전히 표시합니다. 넓은 화면에서는 레벨명·시작 버튼 양옆에 배치하고, 두 카드와 중앙 버튼을 함께 놓을 공간이 부족하면 두 카드 위 또는 미니맵 아래에 시작 버튼을 둡니다. 하단 안내와 HUD 공간은 비워 둡니다.

새 프레임의 아랫칸은 더 짧으므로 `RoundOverlays.jsx`의 `PreparationLayout`이 실제 DOM 문구 높이와 안전 영역 높이를 비교해 양쪽 카드에 공통 최소 폭을 적용합니다. 글꼴 확대 시에도 글자를 줄이거나 자르지 않습니다. 좁은 화면은 시작 버튼·왼쪽 카드·오른쪽 카드 순서의 한 열로 바꾸고, 필요한 카드 폭이 화면보다 크면 카드 콘텐츠 안에서 좌우로 이동해 읽을 수 있습니다. 낮은 화면은 전체 페이지를 세로 스크롤해 시작 버튼과 문구에 접근합니다. 안전 영역은 왼쪽 원본 좌표에서 그림 `(170,215,746,615)`·문구 `(170,940,746,280)`, 오른쪽에서 그림 `(205,245,674,600)`·문구 `(200,960,684,260)`이며 `readyCardData.js`에서 정규화합니다.

실제 에셋은 [`public/assets/ui/ready-cards/`](public/assets/ui/ready-cards/)에 14개를 연결했으며 누락 파일은 없습니다. 앞면 프레임 2개, 좌우 뒷면 2개, `lv1_card1.png`부터 `lv5_card2.png`까지 레벨별 일러스트 10개입니다. 새 앞면은 사용자가 제공한 `Glowing Halloween Pumpkin Card Frame.png`를 `cardframe1.png`로, `Ornate Halloween Ghost Card Frame.png`를 `cardframe2.png`로 연결했으며 파일 내용은 바꾸지 않았습니다. 뒷면과 일러스트는 이전 파일을 그대로 사용합니다. `lv1_card1.png`는 알파 채널이 없는 RGB 불투명 일러스트이고, 나머지 13개는 원래 알파 채널을 유지합니다. 프레임 바깥의 투명도나 내부 보라색 속지를 변경하거나 어두운 픽셀을 제거하지 않았습니다.

새 앞면 왼쪽 PNG는 1086×1448, 오른쪽은 1084×1451이며 뒷면 둘은 1086×1448입니다. 반투명 가장자리를 제외한 `alpha > 128` 경계는 새 앞면 왼쪽 `(78,31)–(1011,1356)`·933×1325, 오른쪽 `(97,42)–(987,1356)`·890×1314입니다. 뒷면 몸체는 왼쪽 890×1321·오른쪽 896×1311을 유지합니다. `readyCardData.js`의 `rect`는 오른쪽 이미지의 `contain` 표시로 생기는 작은 여백도 3:4 공통 좌표계에 반영합니다. `frontAlignment`·`backAlignment`는 몸체 높이를 1320px, 세로 중심을 699px로 맞추는 비례 변환입니다. 정규화 후 몸체 폭은 앞면 왼쪽 약 929px·오른쪽 약 894px, 뒷면 왼쪽 약 889px·오른쪽 약 902px입니다. 기존 프레임의 폭 차이 9~10%에 관한 제한은 이번 교체로 더 이상 적용되지 않으며, 원본 비율과 상하 장식은 보존합니다.

### 요청 원문과 실제 규칙 대조

사용자가 승인한 두 곳을 수정했습니다. Lv3 왼쪽 본문은 “제한시간도, 부우도 잠깐 쉬어 가!”, Lv5 왼쪽 제목은 “틈틈이, 부우 출동!”, 본문은 “부우가 주기적으로 네 위치를 알고 달려와!”입니다. 그 외 문구는 제공된 초안을 보존하며, 아래의 Lv1 미니맵·아이템 표현과 Lv2·4 탈출 조건 표현은 아직 확인이 필요합니다. 설명에 맞추기 위해 게임 규칙을 바꾸지 않았습니다. 기준 배치는 [`ros2_ws/src/tob_game/config/levels/`](../ros2_ws/src/tob_game/config/levels/)의 공통 YAML이며, 백엔드는 [`backend/app/levels.py`](../backend/app/levels.py)의 `load_level`과 `public_session`을 통해 이를 읽습니다.

| 요청 문구·항목 | 코드에서 확인한 동작과 확인 사항 |
| --- | --- |
| Lv1 “사탕과 아이템은 어디 있을까?”, “부우도 가까이 오면 미니맵에 보여!” | `level1.yaml`에는 사탕 3개가 있고 아이템은 없습니다. [`engine.js`](src/game/engine.js)의 `drawMinimap`은 부우를 항상 그린 뒤 펌킨 주변 밖을 `MINI_DIM = 0.65`로 어둡게 덮습니다. 거리 밖에서 부우가 완전히 사라지는 규칙은 아닙니다. |
| Lv2 “감시존에서 들키면 부우가 네 위치를 알아채!” | 표시용 부채꼴에 진입하기만 하면 제보되는 구조가 아닙니다. [`boo_controller_node.py`](../ros2_ws/src/tob_control/tob_control/boo_controller_node.py)의 `_webcam_point`는 허용 출처의 실제 감지·유효 지도 좌표·신뢰도·프레임·관측 신선도·망토 정책을 검사합니다. 직접 Boo 카메라 관측이 우선입니다. |
| Lv2 “패드에서 ‘트릭 오어 트릿!’ 세 번!”, “불 3개를 모두 켜야 탈출할 수 있어.” | [`interactions.py`](../ros2_ws/src/tob_game/tob_game/interactions.py)의 `advance`·`treat_stage`가 패드 안 총 4초 체류를 자동 누적해 3단계 램프를 만듭니다. 나갔다 와도 진행을 보존하며 음성 입력은 없습니다. 모든 사탕도 모아야 하므로 램프만으로 문이 열리는 뜻이 되지 않도록 문구 확정이 필요합니다. |
| Lv3 원문 “시간도, 감시도 잠깐 쉬어 가!” → 승인 후 “제한시간도, 부우도 잠깐 쉬어 가!” | `engine.js`의 `USE_ITEM_KEYS`·`useItem`과 `interactions.py`의 `use_item`에 따라 획득 후 보관했다가 1 키 한 번으로 사용합니다. `level3.yaml` 효과와 [`rules.py`](../ros2_ws/src/tob_game/tob_game/rules.py)의 `evaluate`에 따르면 제한시간과 Boo 행동을 멈추며 펌킨·트릿 진행·일반 판정은 계속됩니다. 고정 웹캠 인식·표시 전체를 멈추는 효과가 아니므로 승인된 문구로 효과 범위를 명확히 했습니다. |
| Lv3 “부우의 탐색이 더 꼼꼼”, “파수꾼도 하나 더” | [`control.yaml`](../ros2_ws/src/tob_control/config/control.yaml)의 `level3`과 컨트롤러 `_apply_level`에 추가 순찰 회전·속도·의심 충전·웹캠 2개 설정이 있습니다. MOCK의 의심 충전과 순찰은 [`mock_bridge.py`](../backend/app/bridge/mock_bridge.py)의 별도 구현이므로 ROS와 동일하지 않습니다. |
| Lv4 “투명망토로 모습을 숨겨봐!” | 망토도 획득 후 2 키로 사용합니다. `level4.yaml`의 `blocks_webcams: true`, 컨트롤러 `_set_cloak`·`_cloak_blocks_source`, `rules.py`의 망토 분기에 따라 Boo 직접 감지·피격과 웹캠 제보 입력을 차단합니다. 원시 카메라 인식을 끄는 효과는 아니며, Lv5의 위치 기반 돌진은 망토 중에도 가능합니다. |
| Lv4 “트릿하우스가 하나 더”, “집집마다 불을 밝히고 탈출하자.” | Lv2·3은 집 1개, Lv4·5는 집 2개이며 각 패드를 독립적으로 완료해야 합니다. [`rules.py`](../ros2_ws/src/tob_game/tob_game/rules.py)의 `exit_enabled`는 모든 사탕과 모든 트릿존을 요구합니다. 성공은 그 뒤 탈출존 안에 있을 때 판정합니다. MOCK도 [`game.py`](../backend/app/game.py)의 `exit_ready`·`_check_gate`에서 같은 조건을 사용합니다. |
| Lv5 원문 “30초마다 부우가 네 위치를 알고 달려와!” → 승인 후 “부우가 주기적으로 네 위치를 알고 달려와!” | ROS `control.yaml`에는 `dash_interval_s: 30.0`이 있지만, 컨트롤러 `_dash_tick`·`_try_dash`는 의심·추격 중 주기를 초기화하고 돌진 종료 후 다시 세며 오래된 펌킨 위치에서는 재시도합니다. [`boo_fsm.py`](../ros2_ws/src/tob_control/tob_control/boo_fsm.py)의 `DashTimer`는 활성 시간만 누적합니다. 승인된 제목·본문으로 고정 30초마다 발동한다는 표현을 수정했습니다. MOCK에는 이 돌진이 없다는 차이는 남아 있습니다(`game.py`의 `_sync_boo`). |

아이템은 Lv3 모래시계 1개, Lv4·5 모래시계와 망토 각 1개가 정의되어 있고 Lv1·2에는 없습니다. 파수꾼은 Lv2 1개, Lv3~5 2개입니다. MOCK 웹캠은 `game.py`의 `mock_webcam`에 명시적 개발 입력을 넣는 방식이며 부채꼴 겹침을 감지로 추정하지 않습니다. 실제 ROS는 고정 카메라 감지·좌표 변환·Boo 제어 경로를 사용합니다. 코드 대조와 프런트 검증은 실제 로봇에서의 인식·주행·감시 범위를 검증한 결과가 아닙니다.

### 앞선 프레임·배치의 검증 기록

아래는 새 큰 윗칸 프레임으로 교체하기 전에 수행한 검증 기록입니다. 새 프레임의 짧아진 문구 칸과 반응형 배치는 별도 재검증 대상입니다.

`npm run art:prepare`로 브리지·로봇을 실행하지 않고 오프라인 세션 스냅샷을 재생성한 뒤 `npm test`의 19개 테스트 파일이 모두 통과했습니다. 새 카드 단위 테스트는 공개 순서·재진입·타이머 정리 등을 다루는 5개 하위 테스트를 포함합니다. `npm run build`도 통과했으며 기존 큰 번들 경고는 남아 있습니다.

브라우저에서는 독립 `ReadyOverlay`와 API·소켓을 대체한 실제 `PlayerPage`를 사용해 공개 순서, 재진입, 움직임 줄이기, 시작 불가 상태, 클릭·실제 Enter 입력, 시작 거절 후 카드 복구와 수락된 테스트 상태 입력의 `run` 전환을 확인했습니다. 실제 `PlayerPage` 시작 흐름은 13개 검사를 통과했습니다. 실제 `HomePage`에서도 레벨 1~5 선택 중 카드가 없고 기존 시작 콜백이 한 번 실행되는 7개 검사를 통과했습니다. 이미지 요청을 차단했을 때에도 문구·시작 버튼을 유지하고 깨진 이미지 아이콘은 노출하지 않았습니다.

일반 글자 크기의 30개 조합과 확대 글자의 20개 조합을 확인한 뒤 발견한 레이아웃 문제를 수정하고 대상 화면을 다시 점검했습니다. 최종 1366×768 준비 화면에서 두 카드와 시작 버튼·하단 안내·타이머·미니맵·하트·아이템·키 안내의 겹침이 없습니다. 320×568·390×600·844×390에서는 시작 버튼과 두 카드 문구 전체를 스크롤로 읽을 수 있고, 1920×1080·1366×768의 200% 글자에서도 문구가 안전 영역 안에 들어갑니다. 320px 화면에는 약 1px의 반올림 여유가 남습니다. 움직임 줄이기에서는 두 앞면이 즉시 표시되고 회전·반복 효과의 계산된 애니메이션이 꺼지는 것까지 확인했습니다.

실제 백엔드·게임 소켓·로봇은 사용하지 않았고, 시각 점검의 GLTF 모델은 기존 대체 모델을 사용했습니다. 실제 로봇의 게임 시작·인식·주행과 모든 화면 크기를 검증한 결과는 아닙니다. 로컬 점검 화면과 JSON 기록은 git 제외 경로인 [`artifacts/art-preview/ready-cards/`](../artifacts/art-preview/ready-cards/)에 보관했습니다. [`ready-desktop.png`](../artifacts/art-preview/ready-cards/ready-desktop.png)는 실제 `PlayerPage`에 테스트 세션을 넣은 화면입니다.

### 새 프레임 교체 후 검증

교체 후 `npm test`의 19개 테스트 파일과 `npm run build`가 통과했습니다. 빌드는 96개 모듈을 처리했으며 기존 500KB 초과 번들 경고가 남아 있습니다. 새 프레임은 5개 레벨에서 1920×1080·1366×768·390×844·320×568 및 200% 글자 설정으로 그림 비율, 문구 안전 영역, 스크롤 접근성을 확인했습니다. API·소켓을 대체한 실제 `PlayerPage`에서도 시작 버튼과 HUD를 가리지 않는 것을 확인했습니다. [새 프레임 전체 화면](../artifacts/art-preview/ready-cards/ready-new-frames-desktop.png)과 [노트북 크기에서 문구를 스크롤한 화면](../artifacts/art-preview/ready-cards/ready-new-frames-laptop.png)을 남겼습니다. 큰 윗칸 때문에 낮은 화면에서는 설명 문구를 보려면 세로 스크롤이 필요합니다.
