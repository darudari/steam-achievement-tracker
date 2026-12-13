# steam-achievement-tracker

Steam 게임의 공개 데이터를 자동으로 모아 CSV로 쌓는 프로젝트입니다.
GitHub Actions가 실행하므로 컴퓨터를 꺼 둬도 수집됩니다.

| 워크플로 | 주기 | 수집 내용 |
|---|---|---|
| `Daily Steam collection` | 매일 한국 시간 09시 17분경 | 업적 달성률, 상점 정보·가격·리뷰·태그, 리뷰 추이, 뉴스, 인기 순위, 동접 일별 요약 |
| `Hourly concurrent players` | 매시 7분경 | 동접자 수 |

## 처음 한 번만 하기

1. 이 저장소의 **Settings → Secrets and variables → Actions → New repository secret**
2. Name: `STEAM_API_KEY` / Secret: 발급받은 Steam Web API 키
   - 키가 없어도 달성률은 수집되지만, 업적 이름·설명은 비어 있습니다. 나머지 수집에는 키가 필요 없습니다.
3. **Actions** 탭에서 두 워크플로를 각각 **Run workflow** 로 한 번씩 실행해 봅니다.

## 수집 대상 바꾸기

`games.csv` 에 `app_id,name` 한 줄을 추가하거나 지우면 됩니다. 모든 수집에 같은 목록이 쓰입니다.

**자동 목록 (`games_auto.csv`)**: 매일 수집이 끝날 때 `update_auto.py` 가 Steam 인기 순위 상위 100 게임 중 `games.csv` 에 없는 게임을 자동으로 넣습니다. 자동 목록 게임도 업적·동접·상점·리뷰·뉴스를 똑같이 수집합니다.
- 순위에서 빠진 지 30일이 지나면 `active=0` 이 되어 수집을 멈춥니다. 다시 순위에 들면 `active=1` 로 돌아옵니다. 그동안 쌓인 데이터는 지우지 않습니다.
- 순위는 Steam이 주는 전날 기준(UTC)이라, 새로 들어온 게임은 다음 날부터 수집됩니다.
- 직접 고치지 마세요. 꼭 계속 보고 싶은 게임은 `games.csv` 로 옮기면 됩니다.
App ID는 Steam 상점 주소의 `/app/숫자/` 부분입니다.
업적이 없는 게임도 넣을 수 있습니다. 동접, 상점 정보, 리뷰, 뉴스는 업적과 상관없이 수집됩니다.

## 쌓이는 데이터 (`data/`)

### 업적 (매일)

| 파일 | 내용 |
|---|---|
| `snapshots/날짜.csv` | 그날 수집한 업적별 달성률 (한국 시간 기준, 하루 1파일) |
| `achievements.csv` | 업적 목록, 이름·설명, 최초 관측일(`first_seen_at`), 마지막 확인일, 활성 여부 |
| `changes.csv` | 신규(`added`), 사라짐(`disappeared`), 재등장(`reappeared`), 이름·설명 변경 기록 |
| `collect_log.csv` | 게임별 업적 수집 성공·실패 기록. 변화가 없어도 매번 남습니다 |

- `first_seen_at` 은 **실제 추가일이 아니라 처음 관측한 날**입니다. 게임을 처음 수집한 날의 업적은 모두 그날로 기록됩니다.
- 게임을 처음 수집하는 날에는 업적 전체를 `added` 로 기록하지 않습니다.
- `collect_log.csv` 의 `status`: `ok` / `no_achievements`(업적이 없거나 비공개) / `failed`(3회 재시도 후 실패)

### 동접자 수

| 파일 | 내용 |
|---|---|
| `ccu/YYYY-MM.csv` | 매시간 측정한 동접자 수 (한국 시간 기준, 월별 파일). `status`: `ok` / `no_data`(Steam이 값을 주지 않음) / `failed` |
| `ccu_daily.csv` | 날짜별 요약: 측정 횟수, 최고, 최고였던 시각, 평균, 최저 |

- 측정은 **그 시각 한 순간의 값**입니다. 하루 최고는 측정한 시각들 중 최고라서 실제 최고보다 낮을 수 있습니다.
- GitHub 예약 실행은 몇 분 늦거나 드물게 건너뛰므로, `samples`(측정 횟수)가 24보다 적은 날이 있을 수 있습니다. 같은 시간에 두 번 측정했으면 한 번만 셉니다. 요약은 매일 아침 9시쯤 만들어지므로, 가장 최근 날짜 행은 그날 오전까지만 반영된 미완성 값입니다(다음 날 다시 계산됨).

### 상점·리뷰·뉴스·순위 (매일)

| 파일 | 내용 |
|---|---|
| `store_daily.csv` | 게임별 하루 1행: 가격(원), 할인율, 할인 종료일, 리뷰 수·긍정 비율·평가 등급(전체/한국어), 출시일, 태그 번호, 플랫폼, Steam Deck 호환 등급 |
| `game_info.csv` | 개발사, 배급사, 출시일, 지원 언어 수, 카테고리 번호, 상위 태그 이름 (최신본) |
| `reviews_daily.csv` | 리뷰 추천/비추천 수. `period` 가 `day` 이면 일 단위(Steam이 주는 최근 30일), `month`·`week` 이면 그 기간 합계 |
| `news.csv` | 공식 뉴스·패치 공지의 제목과 주소. 본문은 저장하지 않습니다 |
| `charts_daily.csv` | Steam 인기 순위 상위 100 (`peak_in_game` 은 Steam이 주는 값 그대로) |
| `collect_log_store.csv` | 항목별 성공(`ok`)·일부 실패(`partial`)·실패(`failed`) 기록 |
| `ref/tags.csv` | 태그 번호 → 이름 표 (매주 월요일 갱신) |

- `store_status` 가 `1` 이 아니면 그 게임은 한국 상점에서 조회되지 않는 상태입니다. (예: 지역 제한)
- 처음 실행한 날의 `news.csv` 에는 과거 공지도 들어 있습니다. 실제 게시 시각은 `published_at`, 처음 수집한 시각은 `first_seen_at` 입니다.
- 가격은 한국 원화 기준이고, 할인이 없으면 원가와 판매가가 같습니다.

## 한 파일로 합쳐 보기 (업적)

```
python merge.py
```

`export/all_snapshots.csv` 가 만들어집니다. 날짜, 게임명, 업적 이름, 달성률이 한 줄에 들어 있어 엑셀에서 바로 열 수 있습니다.

## 내 컴퓨터에서 실행해 보기

```
$env:STEAM_API_KEY="발급받은키"     (Windows PowerShell)
export STEAM_API_KEY=발급받은키     (Mac/Linux)
python collect.py          # 업적
python collect_store.py    # 상점·리뷰·뉴스·순위
python collect_ccu.py      # 동접자 수 (한 번 측정)
python ccu_summary.py      # 동접 일별 요약
```

Python 3.9 이상이면 되고 따로 설치할 패키지는 없습니다.
Windows에서 `python` 이 Microsoft Store를 열면 `python` 대신 `py` 를 쓰세요.

- 실행하면 `data/` 의 파일이 바뀝니다. 같은 파일을 GitHub 자동 수집도 고치므로, **시험 삼아 돌릴 때는 폴더를 복사해서 복사본에서** 실행하세요. 그대로 올리면 충돌이 날 수 있습니다.
