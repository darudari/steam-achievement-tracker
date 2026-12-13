#!/usr/bin/env python3
"""자동 목록 갱신: Steam 인기 순위(최근 날짜) 상위 100 게임을 games_auto.csv 에 반영한다.

- 지정 목록(games.csv)에 있는 게임은 넣지 않는다.
- 순위에 새로 들어온 게임은 추가, 이미 있으면 마지막 순위 진입일(last_in_chart)만 갱신.
- 순위에서 빠진 지 30일이 지나면 active=0 으로 바꿔 수집을 멈춘다. 다시 들어오면 active=1.
- 다른 수집(업적·상점·리뷰·뉴스·동접)은 지정 목록 + active=1 인 자동 목록을 똑같이 수집한다.

매일 수집에서 collect_store.py(순위 수집) 다음에 실행한다. 표준 라이브러리만 사용.
"""

import sys
from datetime import date, timedelta

from collect_store import BATCH, CHARTS_CSV, fetch_store_items
from steamlib import AUTO_CSV, GAMES_CSV, FetchError, read_csv, with_retry, write_csv

FIELDS = ["app_id", "name", "first_added", "last_in_chart", "best_rank", "active"]
DROP_AFTER_DAYS = 30


def main():
    charts = read_csv(CHARTS_CSV)
    if not charts:
        print("인기 순위 데이터가 없습니다.")
        return 1
    latest = max(r["date"] for r in charts)
    ranks = {r["app_id"]: int(r["rank"]) for r in charts if r["date"] == latest}
    fixed = {r["app_id"].strip() for r in read_csv(GAMES_CSV)}
    rows = {r["app_id"]: r for r in read_csv(AUTO_CSV)}

    new_ids = [a for a in ranks if a not in fixed and a not in rows]
    names = {}
    for i in range(0, len(new_ids), BATCH):
        chunk = new_ids[i:i + BATCH]
        try:
            items, _ = with_retry(lambda: fetch_store_items(chunk))
            names.update({str(it.get("id")): it.get("name", "") for it in items})
        except FetchError as e:
            print(f"- 이름 조회 실패 ({e.message}). 이름은 비워 두고 추가합니다.")

    for app_id, rank in ranks.items():
        if app_id in fixed:
            continue
        row = rows.setdefault(app_id, {"app_id": app_id, "name": names.get(app_id, ""),
                                       "first_added": latest, "best_rank": str(rank)})
        row["last_in_chart"] = latest
        row["best_rank"] = str(min(rank, int(row.get("best_rank") or rank)))

    cutoff = (date.fromisoformat(latest) - timedelta(days=DROP_AFTER_DAYS)).isoformat()
    for row in rows.values():
        row["active"] = "0" if row["app_id"] in fixed or row["last_in_chart"] < cutoff else "1"

    out = sorted(rows.values(), key=lambda r: (r["active"] != "1", ranks.get(r["app_id"], 999)))
    write_csv(AUTO_CSV, FIELDS, out)
    active = sum(r["active"] == "1" for r in out)
    print(f"순위 날짜 {latest}: 새로 추가 {len(new_ids)}개, 수집 중 {active}개, 중지 {len(out) - active}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
