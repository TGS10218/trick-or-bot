# 리플레이 — 리더보드의 다른 사람 플레이 다시 보기

리더보드에 있는 클리어 판을 지도 위에서 다시 틀어 보고, 두 판을 한 지도에 겹쳐 비교하는 기능이다.
서버가 판 도중 펌킨·부우의 길, 부우 의심 게이지, 사건을 모아 두었다가 **클리어한 판만** 파일 하나로 저장하고,
웹은 그 파일을 받아 보간해서 재생한다.

이 문서는 기능을 만들 때 기준이 된 **API 설계서(v2 축약판, 이하 "설계서")**와 **제작 단계 T0~T9**에 맞춰
무엇이 어떻게 구현되어 있는지, 설계서와 달라진 곳이 어디인지를 정리한다.

---

## 1. 한눈에 보기

| 구분 | 내용 |
|---|---|
| 기록 | `Game`을 0.1초마다 읽기만 하는 관찰 태스크(`ReplayLog`)가 길·게이지·사건을 메모리에 쌓고, 클리어 때 `backend/data/replays/{판 번호}.json`으로 저장 |
| 조회 | `GET /api/replays/{record_id}`(재생 데이터), `GET /api/leaderboard?lv=&replay=1`(줄마다 재생 상태) |
| 재생 화면 | 지도 위 펌킨 이동·지나온 길, 사건 타임라인(누르면 2초 전으로 점프), 의심 게이지 그래프, 재생·일시정지·배속(5×·10×, 기본 5×), 부우 위치·길 보기 버튼(기본 꺼짐) |
| 비교 화면 | 같은 레벨의 두 판을 한 지도에 겹쳐 같은 시계로 동시에 재생하고, 사건 시각을 표로 비교 |
| 원칙 | `game.py`·`ros2_ws`는 수정하지 않는다. 기록이 실패해도 게임과 점수 저장은 그대로. `REPLAY_LOG=0`으로 끌 수 있다 |

```
[게임 진행]
  Game ──(읽기만, 0.1초마다)──> ReplayLog ──> ReplayRecorder ──(클리어)──> backend/data/replays/{round_id}.json
  bridge.pumpkin/boo_pose_checked (위치+나이)                         over·리셋이면 버림

[리더보드]                                                                       [재생 화면]
  GET /api/leaderboard?replay=1 ── 줄마다 ready/none/missing/legacy ──> "보기"/"비교" 버튼
  GET /api/replays/{record_id} ── 파일 본문(캐시) ──────────────────> replayEngine.js ─> ReplayPage / ComparePage
```

---

## 2. 제작 단계 T0~T9 구현 현황

| 단계 | 설계서의 내용 | 현재 상태 | 위치 |
|---|---|---|---|
| T0 | 착수 전 읽기 전용 확인, 정지 중 위치 공백·지도 정렬 실물 확인 | 기록 폴더는 `.gitignore`의 `backend/data/`에 포함. **실물 실측(ros2 bag, 지도 정렬)은 아직 안 함** | — |
| T1 | 판 번호·판 길이를 `last_clear`와 `records`에 저장 | **최소 구현.** `records`에 연결 열 4개를 덧붙이고, 리플레이가 저장된 판의 기록에 판 번호·형식 버전·레벨 지문·시험 여부를 남김 (6장). 판 길이 저장은 기록 일치 확인(API 6)을 안 만들어서 생략 | `records.py`, `replay_session.py`, `main.py` |
| T2 | 파일 내용 구성(필드와 형식) | 구현 (3장) | `replay_recorder.py` 머리 주석, `replay_session.save` |
| T3 | 기록기 | 구현. 순수 로직이라 게임·ROS 없이 시험 | `backend/app/replay_recorder.py` |
| T4 | mock 연결, ROS 없이 끝까지 검증 | 구현. `Game`을 읽기만 하는 관찰 태스크 | `backend/app/replay_session.py`, `main.py` |
| T5 | ROS 연결(위치 구독, 같은 신선도 설정) | 구현. 위치에 나이(age)를 붙인 `*_pose_checked` 추가(기존 함수는 그대로). **실물 TF에서는 미확인** | `backend/app/bridge/base.py`, `ros_bridge.py` |
| T6 | API 3종과 상태 판정 | 구현 (5장) | `backend/app/replay_api.py`, `records.py`, `main.py` |
| T7 | 재생 엔진(순수 JS) | 구현. 화면 없이 `node --test`로 시험 | `frontend/src/game/replayEngine.js`, `replayView.js` |
| T8 | 재생 화면 | 구현 (7장). 설계서에 없던 비교 화면 추가 | `frontend/src/pages/ReplayPage.jsx`, `ComparePage.jsx` |
| T9 | 통합과 실물 한 판 반영 | mock으로 전체 흐름(클리어 → 저장 → 리더보드 → 보기 → 재생 → 복귀) 확인. **실물 한 판은 미확인** | — |

### 설계서의 API 6항목

| 설계서 항목 | 현재 |
|---|---|
| API 1. 이벤트 1개 생성 | 만들지 않음 (기록기가 메모리에 쌓고 클리어 때 파일로 확정) |
| API 2. 이벤트 1개 조회 | 만들지 않음 (개발 중 확인은 파일을 직접 열어서) |
| API 3. 레코드의 이벤트 리스트 → `GET /api/replays/{record_id}` | 구현. 404/409/410, 오래 캐시 |
| API 4. 리더보드 목록에 재생 상태 추가 | 구현. `replay=1`을 붙일 때만 추가(기본 응답은 예전 그대로) |
| API 5. 옛 리플레이 처리 | 구현. 변환하지 않고 열면 409 |
| API 6. 기록 일치 확인(0.3초), 연결 안 된 파일 정리 | **구현하지 않음** |

---

## 3. 저장 파일 형식 (FMT 1)

`backend/data/replays/{round_id}.json`. 한 줄 JSON이고, 한 번 만들면 바꾸지 않는다.
닉네임과 영상은 담지 않는다.

| 키 | 내용 |
|---|---|
| `meta` | `fmt`(형식 버전), `game_version`(git 짧은 해시), `level`, `level_fp`(레벨 지문), `duration_ms`(진행 시계 길이), `timer_ms`(카운트다운 시계로 잰 시간), `end_reason`(`cleared`), `mock`(시험 기록 여부), `recorder`(`backend`) |
| `tracks` | `pumpkin`, `boo`: `[[t, x, y, yaw], ...]`. 위치 [m]는 소수 3자리, yaw [rad]는 2자리 |
| `gaps` | `pumpkin`, `boo`: 위치를 못 얻은 구간 `[[from, to], ...]` [ms] |
| `sg` | 부우 의심 게이지 `[[t, 값 0~1], ...]` |
| `events` | `{t, kind, actor, x, y, ...}` 목록. 파일 안 순서대로 쌓고 번호는 없다 |

- **시각 `t`**: 첫 `run`이 0인 진행 시간 [ms]. 일시정지 시간은 뺀다. 리더보드 시간(카운트다운)과 시계가 달라서 `meta`에 둘 다 적는다.
- **사건 종류**: `CANDY`(사탕), `HIT`(하트가 깎임, 부우 → 펌킨), `TREAT`(트릿존 완료), `BOO_STATE`(부우 상태 변화, `from`·`to`·`sg`),
  `ITEM_PICKUP`(아이템 획득), `ITEM_USE`(모래시계·망토 사용, `duration_s`), `PAUSE`, `RESUME`.
  "트릿 오어 트릿 외침"은 게임에 없어서 기록하지 않는다.
- **사건 위치 `x`, `y`**: 사건 순간의 마지막 펌킨 위치 한 쌍. 위치가 0.5초 넘게 없었으면 둘 다 `null`(0으로 채우지 않는다). 부우 위치는 사건에 적지 않는다.
- **레벨 지문 `level_fp`**: 재생에 필요한 부분(배치, 좌표 틀, 지도 크기·원점·해상도)의 sha256. 레벨이 바뀌면 옛 리플레이를 가려내는 데 쓴다.

---

## 3-1. 백엔드가 저장하는 데이터 한눈에

디스크에 세 곳, 메모리에 임시로 한 곳이다. 리플레이가 새로 만든 것은 **리플레이 파일**과 **`records` 표의 연결 열 4개**다.

### 디스크 (`backend/data/`, git 제외)
| 위치 | 내용 | 만드는 쪽 |
|---|---|---|
| `replays/{판 번호}.json` | 클리어한 판의 리플레이. 판당 파일 1개, 한 번 만들면 바꾸지 않음 (필드는 3장) | 리플레이 (신규) |
| `records.db`의 `records` 표 | 리더보드 기록 + 리플레이 연결 열 (아래) | 기존 + 연결 열 4개 추가(T1) |
| `admin.db` | 관리자 계정 | 기존 (리플레이와 무관) |

### `records` 표
| 열 | 내용 | 비고 |
|---|---|---|
| `id`, `lv`, `nickname`, `time_s`, `created_at` | 레벨, 닉네임, 클리어 시간, 저장 시각 | 기존 열 그대로 |
| `round_id` | 판 번호(uuid) = 리플레이 파일 이름 | 신규(T1). 같은 판은 한 번만 저장(유일 인덱스 `records_round`) |
| `replay_fmt` | 리플레이 형식 버전 | 신규 |
| `replay_level_fp` | 저장 시점의 레벨 지문 | 신규 |
| `replay_mock` | 시험(mock) 기록이면 1 | 신규 |

- 닉네임을 저장할 때(`POST /api/records`) 그 판의 리플레이가 저장되어 있으면 위 4열을 채운다. 리플레이가 없는 판(`REPLAY_LOG=0`, 상한 초과, 저장 실패)은 4열이 비어 "리플레이 없음"이 된다.
- 리더보드는 이 4열로만 재생 상태를 판정한다(파일은 열지 않는다). 자세한 규칙은 6장.
- 닉네임은 `records`에만 있고 리플레이 파일에는 들어가지 않는다.

### 리플레이 파일의 실제 모습 (mock 6초 판, 일부)
```json
{"meta": {"fmt": 1, "game_version": "unknown", "level": 1, "level_fp": "sha256:15bb96d5…", "duration_ms": 6178,
          "timer_ms": 6273, "end_reason": "cleared", "mock": true, "recorder": "backend"},
 "tracks": {"pumpkin": [[0, -0.7, 3.0, -1.57], [504, -0.9036, 3.0157, -1.57], …],      // 55점
            "boo":     [[0, -3.4947, -1.7987, 1.467], [302, -3.4884, -1.7385, 1.467], …]},  // 22점
 "gaps": {"pumpkin": [], "boo": []},
 "sg": [[0, 0.0]],
 "events": [{"t": 1617, "kind": "CANDY", "actor": "pumpkin", "candy_id": "c1", "x": -3.3464, "y": 3.2043},
            {"t": 1819, "kind": "HIT", "actor": "boo", "target": "pumpkin", "hp": 2, "x": -3.55, "y": 3.22}, …]}
```
- `duration_ms`는 진행 시계(일시정지 제외), `timer_ms`는 카운트다운 시계로 잰 시간이다. 이 판은 두 값이 약 0.1초 다르다.
- `game_version`이 `unknown`인 것은 그 서버가 git 저장소 밖에서 돌았기 때문이다(git이 없거나 저장소가 아니면 `unknown`).

실제로 저장된 파일 12개(시험용 8, 웹에서 직접 플레이 4)는 [`sample-logs/`](sample-logs/README.md)에 그대로 모아 두었다(mock 판, 닉네임 없음).

### 메모리에만 있는 데이터 (서버가 꺼지면 사라짐)
| 데이터 | 설명 |
|---|---|
| 진행 중인 판의 기록 | 길·게이지·사건을 클리어 때까지 쌓아 둔 것. 실패·리셋하면 버려지고, **판 도중 서버가 재시작되면 그 판의 리플레이는 사라진다** |
| `ReplayLog.saved` | 저장한 판 번호 → `{fmt, level_fp, mock}`. 닉네임을 저장할 때 기록에 연결하려고 최근 64개만 기억 |

### 저장하지 않는 데이터
카메라 영상, 키 입력, 부우 카메라 감지 상자, CCTV 상태, 벽 부딪힘 횟수, 클리어하지 못한 판. 부우 위치는 사건에는 적지 않고 `tracks.boo`에 길로만 저장한다.

### 용량
판 길이에 거의 비례해 1분당 약 12~14KB다(3분 판 약 13KB, 시뮬레이션 측정). **닉네임을 저장하지 않은 판의 파일도 지워지지 않고 쌓이므로** 운영에서는 `backend/data/replays/` 용량을 가끔 확인하거나 주기적으로 정리해야 한다. 실물 로봇 판에서는 위치 기록 간격과 용량이 달라질 수 있다(미확인).

---

## 4. 기록 규칙

상수는 모두 `replay_recorder.py` 맨 위에 모여 있고, **실물 한 판 실측 전의 가정값**이다.

| 상수 | 값 | 뜻 |
|---|---|---|
| `MOVE_M` / `TURN_RAD` / `STILL_MS` | 0.10 m / 0.35 rad(약 20°) / 4000 ms | 직전 기록점에서 이만큼 움직이거나 돌면 기록, 정지 중에도 4초마다 기록. 마지막 점은 반드시 기록 |
| `XY_DIGITS` / `YAW_DIGITS` | 3 / 2 | 저장 소수 자릿수. 파일 크기를 줄이려고 성기게 잡았다 |
| `GAP_MS` / `GAP_STILL_M` | 500 ms / 0.05 m | 유효 위치가 0.5초 넘게 없고 앞뒤 위치가 이보다 멀면 `gaps`에 구간으로 적는다 (같은 자리면 "정지 중 발행 중단"으로 보고 구간이 아님) |
| `POSE_MAX_AGE_S` / `POSE_FUTURE_S` | 0.5 s / 0.05 s | 위치의 나이 상한과 미래 시각 허용. `game_manager`의 값과 맞춘다 |
| `EVENT_POS_MS` | 500 ms | 사건 위치로 쓸 수 있는 마지막 유효 위치의 나이 상한 |
| `SG_DELTA` / `SG_MIN_MS` | 0.05 / 200 ms | 게이지는 이만큼 변했고 직전 기록 후 0.2초가 지났을 때 기록. 부우 상태가 바뀌는 순간은 강제로 기록 |
| `MAX_TRACK_POINTS` / `MAX_EVENTS` | 20000 / 2000 | 상한에 닿으면 **그 판의 리플레이는 저장하지 않는다.** 점수 기록은 정상 저장 |

- **언제 저장하나**: `clear`가 되면 마지막으로 한 번 더 읽어 같은 주기의 마지막 사건까지 반영한 뒤 저장한다. `over`·리셋이면 버린다. 서버가 판 도중 재시작되면 그 판은 사라진다.
- **어떻게 저장하나**: 임시 파일에 쓴 뒤 이름을 바꿔 확정하고, 이미 있으면 덮어쓰지 않는다. 판 번호는 uuid 형식만 받는다(경로 조작 방지).
- **0.1초 주기의 한계**: `Game`이 10 Hz로 갱신하는 값을 읽으므로 사건 시각·위치는 약 ±0.1~0.2초 근사다. `HIT`는 하트가 줄어든 것을 관찰한 시각이다.

---

## 5. API

### `GET /api/replays/{record_id}`
기록 한 줄의 리플레이 전체(3장의 JSON)를 한 번에 돌려준다. 키는 리더보드의 기록 번호이고 판 번호는 밖으로 나가지 않는다.
조회 권한은 리더보드와 같은 공개 수준이다.

| 코드 | 뜻 |
|---|---|
| 200 | 파일 본문. `Cache-Control: public, max-age=31536000, immutable`, `ETag`(판 번호의 해시). `If-None-Match`가 맞으면 304 |
| 404 | 기록이 없거나 리플레이가 없음 (`round_id` 없음 포함) |
| 409 | 옛 버전: 형식 버전 또는 레벨 지문이 현재와 다름. 변환하지 않는다 |
| 410 | 파일 분실 또는 깨짐 |

오류 응답은 `Cache-Control: no-store`다(복구된 뒤에도 오류가 캐시되면 안 열리기 때문).

### `GET /api/leaderboard?lv=&limit=&replay=1`
`replay=1`을 붙이면 줄마다 `replay`와 `mock`을 더한다. 안 붙이면 예전 응답(`rank`, `id`, `nickname`, `time`) 그대로다.
**파일은 열지 않고 존재만 확인하며**, 본문은 싣지 않는다.

| `replay` | 뜻 | 재생 버튼 |
|---|---|---|
| `ready` | 재생 가능 | 켜짐 |
| `none` | 리플레이 없음(옛 기록, `round_id` 없음) | 꺼짐 |
| `missing` | 파일 분실 | 꺼짐 |
| `legacy` | 옛 형식 또는 바뀐 레벨 | 꺼짐 |

---

## 6. T1: 기록과 리플레이 파일을 잇는 `records` 열

리더보드의 재생 상태는 `records`의 아래 열로만 판정한다(파일은 열지 않는다). `Records`가 서버를 시작할 때 옛 DB에 이 열을 덧붙이고(기존 열·기록은 그대로, 이미 있으면 건드리지 않음),
`round_id`에는 같은 판을 한 번만 저장하는 유일 인덱스(`records_round`)를 둔다.

| 열 | 값 | 없으면 |
|---|---|---|
| `round_id` | 판 번호(uuid). 리플레이 파일 이름 `{round_id}.json` | 그 줄은 `none` |
| `replay_fmt` | 형식 버전(`replay_recorder.FMT`) | 형식을 비교하지 않음 |
| `replay_level_fp` | 저장 시점의 레벨 지문(`replay_recorder.level_fp`, 파일의 `meta.level_fp`와 같은 값) | 레벨 변경을 비교하지 않음 |
| `replay_mock` | 시험(mock) 기록이면 1 | 시험 표시를 못 함(`mock: null`) |

**언제 남기나**: 닉네임을 저장할 때(`POST /api/records`). 리플레이를 저장한 `ReplayLog`가 판 번호별로 `{fmt, level_fp, mock}`를 기억해 두었다가(최근 64개),
그 판의 기록을 저장할 때 `Records.add(..., round_id, replay)`로 같이 남긴다.

- **리플레이가 저장된 판의 기록에만** 남긴다. 리플레이가 없는 판(`REPLAY_LOG=0`, 상한 초과, 저장 실패)의 기록은 연결이 비어 "리플레이 없음"이 된다.
- 같은 판 번호가 이미 저장돼 있으면 아무것도 쓰지 않고 `POST /api/records`가 409를 준다.
- 값이 비어 있는 기록(옛 기록)은 리더보드에서 "있음/없음"만 판단하고, `GET /api/replays/{id}`가 파일을 열 때 `meta`로 한 번 더 확인해 옛 버전이면 409를 준다.
- `Records.get`, `Records.replay_infos`가 이 열을 읽는다. 연결 열이 없는 표(다른 쪽이 만든 DB)여도 없는 열은 `None`으로 읽는다.

---

## 7. 화면

리더보드(`LeaderboardPage.jsx`)의 모든 줄에 **보기** 버튼이 있고, 재생할 수 없으면 비활성에 이유(리플레이 없음, 파일 분실, 옛 버전, 미지원)가 적힌다.
mock으로 한 판은 "시험" 배지가 붙는다.

### 재생 화면 (`ReplayPage.jsx`)
- 지도 위 펌킨 이동과 지나온 길(위치 없음 구간은 점선), 탈출문·트릿존·아이템·사탕.
- 타임라인: 부우 상태 구간 색 + 사건 점. 점을 누르면 그 사건 2초 전으로 건너뛴다.
- 의심 게이지 그래프, 재생·일시정지·처음으로, 배속 **5×·10×(기본 5×)**, 스페이스·방향키.
- **부우 위치·길 보기** 버튼(기본 꺼짐): 두 로봇의 지도 정렬을 실물로 확인하기 전이라 기본으로 숨기고, 켜면 부우 아이콘과 하늘색 길을 그린다. 켠 동안 "어긋나 보일 수 있다"는 경고가 표시된다.
  기본값은 `replayView.js`의 `BOO_ON_MAP`이다.
- 효과음 코드는 있지만 "2배속 초과에서는 끈다"는 규칙(`SOUND_MAX_SPEED`) 때문에 5×·10×에서는 항상 꺼져 있다.

### 비교 화면 (`ComparePage.jsx`) — 설계서 범위 밖 추가
리더보드에서 줄의 **비교**로 기준 기록을 고르고(방금 저장한 내 기록이 있으면 미리 선택), 다른 줄의 **비교**를 누르면 열린다.
- 같은 레벨·같은 버전의 두 판만 비교한다(레벨 지문이 다르면 "비교할 수 없습니다").
- 기준(주황)과 비교(하늘색) 펌킨을 한 지도에 그리고 같은 시계로 동시에 재생한다. 먼저 끝난 판은 마지막 위치에 선다. 부우는 그리지 않는다.
- 사건 비교표: 전체 시간, 사탕·트릿존·아이템 시각, 피격·쫓긴 횟수, 차이(비교 − 기준). 항목을 누르면 그 시점 2초 전으로 이동한다.

재생 상태기계(`replayEngine.js`)는 화면·소리·네트워크와 무관한 순수 로직이다: 위치 선형 보간, yaw 최단 각도 보간, 위치 없음 구간은 마지막 위치 유지,
사건은 한 번씩만 발사, 배속·건너뛰기. 두 판을 비교할 때는 엔진을 판마다 하나씩 만들어 같은 시간만큼 함께 진행한다.

---

## 8. 설정·실행·시험

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `REPLAY_LOG` | 켬 | `0`이면 기록하지 않는다 |
| `TOB_REPLAY_DIR` | `backend/data/replays` | 리플레이 파일 폴더 |

```bash
# 백엔드 (mock 서버)
cd backend && MOCK=1 .venv/bin/python -m uvicorn app.main:app --port 8000

# 시험
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest backend/test        # 리플레이 시험: test_replay_*.py, test_bridge_pose_checked.py
cd frontend && node --test test/*.test.js                                       # 리플레이 시험: test/replay-*.test.js
```

| 시험 파일 | 개수 | 확인하는 것 |
|---|---|---|
| `backend/test/test_replay_recorder.py` | 24 | 시계, 길 압축, 위치 없음 구간, 사건, 게이지, 상한, 레벨 지문, 프런트 샘플 모양 |
| `backend/test/test_replay_session.py` | 16 | `Game` 연동(클리어 저장, 실패·리셋 미저장, 오류 격리, 상한 초과), 파일 쓰기 |
| `backend/test/test_records_replay_link.py` | 7 | 옛 DB 올리기, 저장할 때 연결 값 남기기, 같은 판 한 번만, `POST /api/records` 연동 |
| `backend/test/test_replay_api.py` | 18 | 리더보드 상태, 404/409/410, 캐시, 기록 조회 |
| `backend/test/test_bridge_pose_checked.py` | 7 | 위치 나이 계산 |
| `frontend/test/replay-engine.test.js` | 24 | 보간, 배속, 건너뛰기, 사건 발사, 실제 샘플 재생 |
| `frontend/test/replay-view.test.js` | 8 | 버튼 상태, 사건 라벨·효과음 매핑, 시간 표시, 비교표 계산 |

이 브랜치 기준으로 백엔드는 4개(`numpy` 1개, 레벨 설정 3개), 프론트는 3개(`exterior-environment`, `interaction-environment`, `treat-pad`)가
리플레이와 무관하게 이미 실패하고 있다(최신 `development`만 받아도 같다).

---

## 9. 설계서와 달라진 점

| 설계서 | 현재 | 이유 |
|---|---|---|
| 배속 0.5·1·2·4 | **5×·10×(기본 5×)** | 판이 길어서 1배속은 너무 느림 (요청) |
| 효과음은 2배속 이하에서 재생 | 5×·10×뿐이라 효과음이 항상 꺼짐 | 위 변경의 결과. 켜지 않기로 함 |
| 위치 기록 0.05 m / 약 10° / 정지 2초 | **0.10 m / 약 20° / 4초**, 소수 3·2자리 | 파일 크기를 줄이려고 (3분 판 약 57% 감소, 재생 오차 최대 약 8 cm) |
| 상한을 넘으면 저장하지 않음 | 같음 | 설계서대로 맞춤 |
| 재생 버튼은 재생 가능한 기록에서만 켬 | 버튼은 항상 보이고 불가능하면 비활성 + 이유 | 어떤 줄이 왜 안 되는지 보이게 (요청) |
| 부우는 지도에 안 그림(스위치 기본 꺼짐) | 기본 꺼짐은 같고, 화면 버튼으로 켤 수 있음 | 부우 길을 보고 싶다는 요청 |
| 리더보드에 재생 상태를 추가 | `replay=1`일 때만 추가 | 기존 응답과 기존 시험(`test_leaderboard_api_is_unchanged`)을 지키려고 |
| 기록 일치 확인(API 6), 연결 안 된 파일 정리 | 구현하지 않음 | 범위 축소 (승인) |
| 응답 gzip | 없음 | 파일이 작고(3분 판 수십 KB), 오래 캐시하므로 생략 |
| ETag = 판 번호 | 판 번호의 해시 | 판 번호는 밖으로 나가지 않는다는 원칙과 충돌해서 |
| 비교 화면 | 추가 | 요청 |

---

## 10. 알려진 한계와 남은 확인

- **T1 병합 주의**: 다른 작업(`feature/session-stats`의 회차 통계, 미커밋)도 `records.round_id`와 같은 판 한 번만 저장하는 규칙을 가지고 있다. 열 이름을 `round_id`로 맞췄지만, 그쪽은 판 번호를 항상 저장하고 이쪽은 **리플레이가 저장된 판에만** 저장한다. 병합할 때는 한쪽의 표 정의(DDL)로 합치고 `replay_fmt`·`replay_level_fp`·`replay_mock` 세 열과 `main.py`의 저장 부분(`save_record`)을 같이 옮겨야 한다. 판 번호를 항상 저장하게 되면 리플레이가 없는 기록이 "파일 분실"로 보이므로, 그때는 파일 존재 확인으로 `none`/`missing`을 가르는 규칙을 다시 정해야 한다.
- **실물 확인이 한 번도 없다.** 모든 확인은 mock 판이다. 정지 중 위치 발행 공백, 실제 TF의 위치 나이, 두 로봇의 지도 정렬, 가정값(위 4장) 조정이 남아 있다.
- **부우 길은 정렬 확인 전**이라 어긋나 보일 수 있다. mock 부우는 순찰 지점 사이를 직선으로 가서 벽을 통과하는 것도 mock의 특성이다.
- 판 도중 서버가 재시작되면 그 판의 리플레이는 사라진다(메모리에만 있음).
- 재생 데이터는 `immutable`로 1년 캐시되므로, 개발 중 DB를 지우고 같은 기록 번호가 다른 판으로 다시 만들어지면 브라우저가 옛 응답을 보여 줄 수 있다(강력 새로고침 필요). 기록 번호가 재사용되지 않는 운영 DB에서는 해당 없음.
- 레벨 선택 화면에서 리더보드로 가는 길은 없다(클리어 후 저장했을 때만 열린다). 새 문구는 한영 전환 확장에 번역이 등록되어 있지 않다.
- 다른 작업(`RoundRecorder`, 20 Hz, SQLite)이 같은 `Game`을 읽는 기록기를 따로 가지고 있다. 병합하면 관찰자가 둘이 되고 시계 단위(카운트다운 초 / 진행 시간 ms)가 다르다.

---

## 11. 파일 목록

| 파일 | 역할 |
|---|---|
| `backend/app/replay_recorder.py` | 기록기와 파일 형식 설명, 레벨 지문 (게임·ROS와 무관한 순수 로직) |
| `backend/app/replay_session.py` | 관찰 태스크 `ReplayLog`(저장한 판의 연결 정보 `saved` 포함), 파일 저장 `save` |
| `backend/app/replay_api.py` | 재생 데이터 조회, 리더보드 재생 상태 |
| `backend/app/records.py` | 연결 열 덧붙이기(T1), `Records.add`(판 번호·리플레이 정보 저장), `Records.get`, `Records.replay_infos` |
| `backend/app/bridge/base.py`, `ros_bridge.py` | 위치에 나이를 붙이는 `*_pose_checked` 추가 |
| `backend/app/main.py`, `settings.py` | 관찰 태스크 시작·종료, 라우터, `replay=1`, 기록 저장 때 연결 값 남기기(T1), 설정 |
| `frontend/src/game/replayEngine.js` | 재생 상태기계 (보간, 배속, 건너뛰기, 사건 발사) |
| `frontend/src/game/replayView.js` | 버튼 상태, 사건 라벨·색·효과음, 시간 표시, 비교표 계산 |
| `frontend/src/game/replayCanvas.js` | 재생·비교가 같이 쓰는 지도 그리기 도구 |
| `frontend/src/pages/ReplayPage.jsx`, `ComparePage.jsx`, `replay.css` | 재생 화면, 비교 화면 |
| `frontend/src/pages/LeaderboardPage.jsx`, `App.jsx` | 리더보드의 보기·비교 버튼, 화면 전환 |
