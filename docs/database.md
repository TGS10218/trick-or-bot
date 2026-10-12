# Trick or Bot — 데이터 저장 설계

**기준일:** 2026-10-12  
**기준 코드:** `backend/app/records.py`, `backend/app/main.py`, `ros2_ws/src/tob_game/tob_game/round_logger.py`, `game_manager_node.py`

---

## 1. 개요

게임이 끝난 뒤에도 남는 데이터는 두 곳에 저장된다. 둘은 서로 연결되어 있지 않다.

| 저장소 | 형식 | 위치 | 쓰는 쪽 | 내용 |
|---|---|---|---|---|
| 클리어 기록 | SQLite | `backend/data/records.db` | 웹 백엔드 (PC4) | 플레이어가 닉네임을 입력해 저장한 클리어 시간. 리더보드에 쓴다 |
| 회차 결과 로그 | JSON Lines | `~/.local/state/tob_game/rounds.jsonl` | game_manager (PC4) | 끝난 회차마다 한 줄. 성공·실패 모두 |

- 진행 중인 회차 상태(사탕, 하트, 타이머)는 메모리에만 있고 저장하지 않는다. 서버를 다시 켜면 사라진다.
- 레벨 · 로봇 설정 YAML은 읽기 전용 입력이며 게임이 쓰지 않는다 (5장).
- `backend/data/`는 `.gitignore`에 들어 있어 저장소에 올라가지 않는다. PC마다 따로 생긴다.

---

## 2. 클리어 기록 (`records.db`)

### 2.1 테이블

```sql
CREATE TABLE IF NOT EXISTS records (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lv         INTEGER NOT NULL,   -- 레벨 번호
    nickname   TEXT    NOT NULL,   -- 1~12자, 앞뒤 공백 제거
    time_s     REAL    NOT NULL,   -- 클리어까지 걸린 시간 (초, 서버 판정값)
    created_at REAL    NOT NULL    -- 저장 시각 (Unix epoch 초, 서버 시계)
);
CREATE INDEX IF NOT EXISTS records_lv_time ON records (lv, time_s);
```

```mermaid
erDiagram
    records {
        INTEGER id PK "AUTOINCREMENT"
        INTEGER lv "레벨"
        TEXT nickname "1~12자"
        REAL time_s "클리어 시간(초)"
        REAL created_at "저장 시각(epoch)"
    }
```

- 테이블은 서버가 처음 켜질 때 없으면 만든다 (`Records.__init__`). 별도 마이그레이션 도구는 없다.
- 인덱스 `(lv, time_s)`는 레벨별 빠른 순 조회(리더보드)를 위한 것이다.
- 기본 키 외에 UNIQUE 제약은 없다. 같은 닉네임이 여러 번 기록될 수 있다.

### 2.2 저장 흐름

```mermaid
sequenceDiagram
    participant B as 브라우저 (클리어 화면)
    participant W as 웹 백엔드
    participant G as Game (메모리)
    participant D as records.db
    G->>G: state = clear 일 때 last_clear = {lv, time, saved:false}
    B->>W: POST /api/records {nickname}
    W->>G: last_clear 확인 (clear 상태 · 미저장)
    W->>D: INSERT (lv, nickname, time_s, created_at)
    W->>G: last_clear.saved = true
    W-->>B: {id, lv, time}
    B->>W: GET /api/leaderboard?lv=1
    W->>D: SELECT ... ORDER BY time_s, id LIMIT n
    W-->>B: {lv, records:[{rank, id, nickname, time}]}
```

- **기록 시간은 서버만 정한다.** 브라우저는 닉네임만 보낸다. `time_s`는 `Game.last_clear.time`으로, 회차 시작 시각 `t0`부터 클리어 판정 시각까지다. ROS 모드에서는 `t0`를 game_manager의 `GameState.elapsed_s`로 거꾸로 계산한다.
- **한 회차에 한 번만 저장한다.** `last_clear.saved`가 참이면 409를 돌려준다. 이 표시는 메모리에만 있다.
- **저장 거절 조건:**
  - 클리어 상태가 아니거나 `last_clear`가 없음 → 409
  - 이미 저장함 → 409
  - 닉네임이 비었거나 12자 초과 → 422

### 2.3 API

| 메서드 · 경로 | 입력 | 출력 | 비고 |
|---|---|---|---|
| `POST /api/records` | `{"nickname": "1~12자"}` | `{"id", "lv", "time"}` | 마지막 클리어 회차를 저장 |
| `GET /api/leaderboard?lv=1&limit=10` | `lv`, `limit` (1~100, 기본 10) | `{"lv", "records": [{"rank", "id", "nickname", "time"}]}` | `time_s` 오름차순, 같으면 먼저 저장한 기록이 위 |

### 2.4 동시성

- 연결 하나를 `check_same_thread=False`로 열고, 읽기·쓰기를 `threading.Lock`으로 감싼다.
- 쓰기마다 바로 `commit()`한다. 서버가 꺼져도 저장된 기록은 남는다.

---

## 3. 회차 결과 로그 (`rounds.jsonl`)

### 3.1 형식

회차가 끝날 때(CLEARED 또는 FAILED) game_manager가 한 줄을 덧붙인다.

```json
{"round_id": "5f0c…", "level": 1, "ended_at_ros_ns": 1791780000000000000, "phase": "CLEARED", "reason": "모든 사탕 획득 후 탈출", "elapsed_s": 86.9, "hp": 2, "collected_candy_ids": ["c1", "c2", "c3"]}
```

| 필드 | 타입 | 내용 |
|---|---|---|
| `round_id` | string | 회차 ID (UUID4). `GameState.round_id`와 같다 |
| `level` | int | 레벨 번호 |
| `ended_at_ros_ns` | int | 끝난 시각 (ROS 시계, 나노초) |
| `phase` | string | `CLEARED` · `FAILED` |
| `reason` | string | `모든 사탕 획득 후 탈출` · `하트 소진` · `제한시간 초과` |
| `elapsed_s` | float | 회차 경과 시간 (초) |
| `hp` | int | 끝났을 때 남은 하트 |
| `collected_candy_ids` | string[] | 모은 사탕 ID |

### 3.2 규칙 (`round_logger.py`)

- 경로는 `game_manager.yaml`의 `result_log_path`이다. 절대 경로여야 하고, 소스·설치 폴더 안은 거절한다.
- 같은 `round_id`는 한 번만 쓴다. 쓰기에 실패하면 에러 로그만 남기고 다시 시도하지 않는다.
- 닉네임은 들어 있지 않다. 성공한 회차도 여기에는 이름 없이 남는다.

---

## 4. 두 저장소의 관계

```mermaid
flowchart LR
    GM[game_manager] -->|회차 끝| J[(rounds.jsonl<br>모든 회차)]
    GM -->|/tob/game/state CLEARED| W[웹 백엔드]
    W -->|last_clear 메모리| W
    B[브라우저] -->|닉네임| W
    W -->|INSERT| R[(records.db<br>저장한 클리어만)]
```

| | `records.db` | `rounds.jsonl` |
|---|---|---|
| 기록 대상 | 닉네임을 입력한 클리어만 | 모든 끝난 회차 |
| 회차 ID | 없음 | 있음 |
| 시간 기준 | 웹 서버 시계로 잰 클리어 시간 | game_manager 경과 시간 |
| 사람이 보는 곳 | 리더보드 화면 | 파일 직접 열람 |

두 저장소를 이어 주는 키가 없어서, 리더보드 기록이 어느 회차인지는 알 수 없다.

---

## 5. 읽기 전용 입력 (설정 파일)

게임 중에 바뀌지 않으며 코드가 쓰지 않는다. 노드별 사용처는 `docs/system_architecture.drawio`에 표시되어 있다.

| 파일 | 쓰는 쪽 | 주요 내용 |
|---|---|---|
| `ros2_ws/src/tob_game/config/levels/level1.yaml` | game_manager · boo_controller · 웹 | 제한 시간, 하트, 사탕 위치 · 반경, 잡힘 조건, 탈출존 |
| `ros2_ws/src/tob_game/config/game_manager.yaml` | game_manager | 판정 주기, 타임아웃, `level_path`, `result_log_path` |
| `backend/config/level1.yaml` | 웹 | 표시 · 영상 · mock 설정, 공통 레벨과 지도 경로 |
| `backend/config/robot.yaml` (`robot_sim.yaml`) | 웹 | 토픽 이름, 조작 속도, mock 손전등 |
| `backend/maps/*.yaml` · `ros2_ws/src/tob_bringup/maps/*.yaml` | 웹 · map_server | 점유 격자 지도 |

---

## 6. 운영 메모

- **백업:** 서버를 끈 뒤 `records.db` 파일 하나를 복사하면 된다. 켜 둔 채로 백업하려면 `sqlite3 backend/data/records.db ".backup records_backup.db"`를 쓴다.
- **기록 초기화:** 서버를 끈 뒤 `backend/data/records.db`를 지우면 다음 실행 때 빈 테이블로 다시 만든다.
- **직접 조회:**
  ```bash
  sqlite3 backend/data/records.db "SELECT lv, nickname, time_s, datetime(created_at,'unixepoch','localtime') FROM records ORDER BY lv, time_s LIMIT 20;"
  ```
- **웹 서버를 켜는 PC가 바뀌면** 리더보드도 그 PC의 `records.db`를 쓴다. PC4 한 대에서만 띄워야 기록이 한곳에 모인다.

## 7. 정해지지 않은 점 [확인 필요]

- 리더보드와 회차 로그를 연결하려면 `records`에 `round_id` 열을 추가해야 한다. 지금 구조에서는 추가 시 기존 행은 빈 값이 된다.
- 클리어 직후 서버를 다시 켜면 `last_clear`가 사라져서 그 회차는 저장할 수 없다.
- 부적절한 닉네임 필터, 기록 삭제 API는 없다. 관리가 필요하면 위 SQL로 직접 지운다.
