# 리플레이 샘플 로그 (mock 12판)

mock 서버(로봇 없이)에서 실제로 한 판을 클리어했을 때 `backend/data/replays/`에 저장된 리플레이 파일 12개를 **그대로** 모아 둔 것입니다(합계 약 158KB).
형식과 필드는 [`../README.md`](../README.md) 3장·3-1장을 보세요. 전부 `meta.mock = true`이고 형식 버전은 `fmt: 1`입니다.

| 파일 | 레벨 | 클리어 시간 | 크기 | 길 점(펌킨 / 부우) | 사건 | 위치 끊김 구간 | 출처 |
|---|---|---|---|---|---|---|---|
| `dd81948a-5e07-40c3-9ec2-ca6305585972.json` | 1 | 6.3초 | 2.7KB | 56 / 22 | CANDY 3, HIT 1 | 없음 | 시험용(자동 조작) |
| `9a931e3c-e30a-4489-9577-55a0519085a6.json` | 1 | 6.3초 | 2.7KB | 55 / 22 | CANDY 3, HIT 1 | 없음 | 시험용(자동 조작) |
| `f4fece84-1373-4f92-b90f-db557733fdbd.json` | 1 | 7.7초 | 3.3KB | 55 / 27 | BOO_STATE 4, CANDY 3, HIT 1 | 1 | 시험용(자동 조작) |
| `85a3c594-f315-43b4-b60e-c741226bd8c1.json` | 1 | 7.8초 | 3.3KB | 55 / 27 | BOO_STATE 4, CANDY 3, HIT 1 | 1 | 시험용(자동 조작) |
| `27332159-43a2-4cab-a0d5-e496ba2be35a.json` | 1 | 10.6초 | 2.6KB | 49 / 22 | BOO_STATE 2, CANDY 3 | 없음 | 시험용(자동 조작) |
| `ebc5074e-c143-4df7-bb10-ccedaa808558.json` | 1 | 12.5초 | 2.7KB | 49 / 26 | BOO_STATE 2, CANDY 3 | 없음 | 시험용(자동 조작) |
| `56eb313b-c745-4256-8f13-30e6afe69ecc.json` | 1 | 12.7초 | 3.4KB | 51 / 44 | BOO_STATE 2, CANDY 3 | 없음 | 시험용(자동 조작) |
| `3755b272-3ad5-438c-9af3-ed405286617d.json` | 1 | 19.2초 | 8.0KB | 186 / 64 | BOO_STATE 2, CANDY 3 | 없음 | 시험용(자동 조작) |
| `9394a982-d0e2-4745-8f5a-dd2bbb470a05.json` | 1 | 135.7초 | 28.7KB | 432 / 448 | BOO_STATE 12, CANDY 3 | 없음 | 웹에서 직접 플레이 |
| `99609d71-b5da-434b-94a9-e3f04ce5956c.json` | 4 | 142.7초 | 16.4KB | 233 / 285 | BOO_STATE 10, CANDY 3, ITEM_PICKUP 2, TREAT 2 | 없음 | 웹에서 직접 플레이 |
| `ac1b9f82-cc7e-4f53-9099-cbbbdbc9c159.json` | 3 | 176.9초 | 37.8KB | 580 / 585 | BOO_STATE 10, CANDY 3, ITEM_PICKUP 1, TREAT 1 | 없음 | 웹에서 직접 플레이 |
| `ebf03f4d-e549-47ea-a0ca-67c02b245dac.json` | 1 | 228.5초 | 46.9KB | 700 / 755 | BOO_STATE 16, CANDY 3 | 없음 | 웹에서 직접 플레이 |

- 닉네임은 파일에 들어 있지 않습니다(닉네임은 `records` 표에만 있습니다). 저장소가 공개라서 이 문서에도 적지 않았습니다.
- **시험용(자동 조작)** 8판: 시험·검증 스크립트가 펌킨을 사탕 위치로 옮겨 만든 판입니다. 6~19초로 짧고 경로가 직선입니다. 위치 끊김 구간이 있는 판은 일부러 낡은 위치를 보내서 만들었습니다.
- **웹에서 직접 플레이** 4판: 사람이 브라우저에서 키보드로 조작한 판입니다(레벨 1·3·4).
- mock 부우는 순찰 지점 사이를 직선으로 이동해서 벽을 통과하므로, 부우 길이 벽 안으로 나오는 것은 mock의 특성입니다(기록 오류가 아닙니다).

## 보는 법
```bash
# 한 판 요약
python3 - <<'PY'
import json
d = json.load(open("docs/replay/sample-logs/<파일>.json"))
print(d["meta"])
print("펌킨 길", len(d["tracks"]["pumpkin"]), "점 / 부우 길", len(d["tracks"]["boo"]), "점 / 위치 없음 구간", d["gaps"])
for e in d["events"]: print(e["t"] / 1000, "초", e["kind"], {{k: v for k, v in e.items() if k not in ("t", "kind", "x", "y")}})
PY

# 보기 좋게 펼치기
python3 -m json.tool docs/replay/sample-logs/<파일>.json | less
```
- 앱의 재생 화면에서 열려면 파일을 `backend/data/replays/`에 두고, `records` 표의 `round_id`(파일 이름)·`replay_fmt`·`replay_level_fp`·`replay_mock` 열로 기록과 연결해야 합니다(리드미 6장). 그냥 복사만 하면 리더보드에 나타나지 않습니다.
- 이 파일들의 레벨 지문(`meta.level_fp`)은 만든 시점의 레벨 설정 기준입니다. 레벨 설정이 바뀌면 앱에서는 "옛 버전"으로 표시됩니다.
