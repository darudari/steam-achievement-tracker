#!/usr/bin/env python3
"""자동 목록 갱신: Steam 인기 순위(최근 날짜) 상위 100 게임을 games_auto.csv 에 반영한다.

- 최근 30일 순위 기록을 모두 본다. 그 안에 순위에 든 게임을 추가하고, 마지막 순위 날짜(last_in_chart)와 최고 순위를 갱신.
- 지정 목록(games.csv)에 있는 게임은 새로 넣지 않는다. 이미 자동 목록에 있으면 기록은 계속 갱신하되 active=0
  (지정 목록에서 빼면 그때 자동 규칙대로 돌아온다).
- 순위에서 빠진 지 30일이 지나면 active=0 으로 바꿔 수집을 멈춘다. 다시 들어오면 active=1.
- 이름이 비어 있는 게임은 매번 다시 조회한다.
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
    cutoff = (date.fromisoformat(latest) - timedelta(days=DROP_AFTER_DAYS)).isoformat()
    ranks = {r["app_id"]: int(r["rank"]) for r in charts if r["date"] == latest and r.get("rank")}
    recent = {}  # app_id -> (마지막 순위 날짜, 최고 순위), 최근 30일
    for r in charts:
        if r["date"] >= cutoff and r.get("rank"):
            last, best = recent.get(r["app_id"], ("", 10 ** 6))
            recent[r["app_id"]] = (max(last, r["date"]), min(best, int(r["rank"])))
    fixed = {r["app_id"].strip() for r in read_csv(GAMES_CSV)}
    rows = {r["app_id"]: r for r in read_csv(AUTO_CSV)}

    new_ids = [a for a in recent if a not in fixed and a not in rows]
    need = new_ids + [a for a, r in rows.items() if not r.get("name")]
    names = {}
    for i in range(0, len(need), BATCH):
        chunk = need[i:i + BATCH]
        try:
            items, _ = with_retry(lambda: fetch_store_items(chunk))
            names.update({str(it.get("id")): it.get("name", "") for it in items if it.get("name")})
        except FetchError as e:
            print(f"- 이름 조회 실패 ({e.message}). 이름은 비워 두고 다음 실행에서 다시 조회합니다.")

    for app_id, (last, best) in recent.items():
        if app_id not in rows and app_id in fixed:
            continue
        row = rows.setdefault(app_id, {"app_id": app_id, "name": "", "first_added": latest, "best_rank": str(best)})
        row["last_in_chart"] = max(last, row.get("last_in_chart") or "")
        row["best_rank"] = str(min(best, int(row.get("best_rank") or best)))
    for app_id, row in rows.items():
        if not row.get("name"):
            row["name"] = names.get(app_id, "")
        row["active"] = "0" if app_id in fixed or row["last_in_chart"] < cutoff else "1"

    out = sorted(rows.values(), key=lambda r: (r["active"] != "1", ranks.get(r["app_id"], 999)))
    write_csv(AUTO_CSV, FIELDS, out)
    active = sum(r["active"] == "1" for r in out)
    print(f"순위 날짜 {latest}: 새로 추가 {len(new_ids)}개, 수집 중 {active}개, 중지 {len(out) - active}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
