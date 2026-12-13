#!/usr/bin/env python3
"""data/snapshots/*.csv 를 하나의 CSV로 합친다 (엑셀·분석용).

사용법:  python merge.py
결과:    export/all_snapshots.csv
         날짜, 게임명, 업적 이름, 달성률이 한 줄에 들어 있다.
"""

import csv
import glob
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, "export")
OUT = os.path.join(OUT_DIR, "all_snapshots.csv")


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main():
    names = {r["app_id"]: r["name"] for f in ("games_auto.csv", "games.csv")
             for r in read_csv(os.path.join(ROOT, f))}
    ach = {
        (r["app_id"], r["achievement_id"]): r
        for r in read_csv(os.path.join(ROOT, "data", "achievements.csv"))
    }
    files = sorted(glob.glob(os.path.join(ROOT, "data", "snapshots", "*.csv")))
    if not files:
        print("합칠 스냅샷이 없습니다. 먼저 collect.py 를 실행하세요.")
        return 1

    os.makedirs(OUT_DIR, exist_ok=True)
    fields = ["date", "collected_at", "app_id", "game_name",
              "achievement_id", "display_name", "percent"]
    count = 0
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for path in files:
            date = os.path.splitext(os.path.basename(path))[0]
            for r in read_csv(path):
                meta = ach.get((r["app_id"], r["achievement_id"]), {})
                w.writerow({
                    "date": date,
                    "collected_at": r["collected_at"],
                    "app_id": r["app_id"],
                    "game_name": names.get(r["app_id"], ""),
                    "achievement_id": r["achievement_id"],
                    "display_name": meta.get("display_name", ""),
                    "percent": r["percent"],
                })
                count += 1
    print(f"{len(files)}일치, {count}행을 {OUT} 에 저장했습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
