#!/usr/bin/env python3
"""data/ccu/*.csv (시간별 동접자 수)를 날짜별로 요약해 data/ccu_daily.csv 를 만든다.

게임·날짜(한국 시간)마다 측정 횟수, 최고, 평균, 최저, 최고였던 시각을 계산한다.
표준 라이브러리만 사용한다.
"""

import glob
import os
import sys

from steamlib import DATA_DIR, read_csv, read_games, write_csv

OUT = os.path.join(DATA_DIR, "ccu_daily.csv")
FIELDS = ["date", "app_id", "game_name", "samples", "peak", "peak_time", "avg", "min"]


def main():
    files = sorted(glob.glob(os.path.join(DATA_DIR, "ccu", "*.csv")))
    if not files:
        print("요약할 동접자 데이터가 없습니다.")
        return 0

    groups = {}
    names = {}
    for path in files:
        for r in read_csv(path):
            if r.get("status") != "ok":
                continue
            try:
                count = int(r["player_count"])
            except (TypeError, ValueError):
                continue
            key = (r["collected_at"][:10], r["app_id"])
            # 같은 시간대에 여러 번 수집했으면(수동 재실행 등) 그 시간의 첫 측정만 쓴다
            groups.setdefault(key, {}).setdefault(r["collected_at"][11:13], (count, r["collected_at"][11:16]))
            names[r["app_id"]] = r.get("game_name", "")

    order = {g["app_id"]: n for n, g in enumerate(read_games())}
    rows = []
    for (date, app_id), by_hour in groups.items():
        samples = list(by_hour.values())
        counts = [c for c, _ in samples]
        peak, peak_time = max(samples, key=lambda s: s[0])
        rows.append({
            "date": date, "app_id": app_id, "game_name": names.get(app_id, ""),
            "samples": len(samples), "peak": peak, "peak_time": peak_time,
            "avg": round(sum(counts) / len(counts), 1), "min": min(counts),
        })
    rows.sort(key=lambda r: (r["date"], order.get(r["app_id"], 10 ** 6)))
    write_csv(OUT, FIELDS, rows)
    print(f"{len(rows)}행을 {OUT} 에 저장했습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
