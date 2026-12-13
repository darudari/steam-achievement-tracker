#!/usr/bin/env python3
"""동접자 수 수집: games.csv 의 모든 게임에서 '지금 이 순간'의 접속자 수를 기록한다.

1시간마다 실행하는 용도. 결과는 data/ccu/YYYY-MM.csv (한국 시간 기준 월별 파일)에 덧붙인다.
Steam API 키는 필요 없다. 표준 라이브러리만 사용한다.
"""

import os
import sys
import time
from datetime import datetime

from steamlib import DATA_DIR, KST, FetchError, append_csv, get_json, read_games, with_retry

CCU_DIR = os.path.join(DATA_DIR, "ccu")
FIELDS = ["collected_at", "app_id", "game_name", "player_count", "status"]
PAUSE = 0.3  # 게임 사이 대기(초)


def fetch_players(app_id):
    url = ("https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
           f"?appid={app_id}")
    resp = (get_json(url) or {}).get("response") or {}
    return resp.get("result"), resp.get("player_count")


def main():
    sys.stdout.reconfigure(errors="replace")  # 한글 Windows 콘솔(cp949)에 없는 문자가 든 게임 이름도 출력되게
    now = datetime.now(KST)
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    games = read_games()
    if not games:
        print("games.csv 에 수집할 게임이 없습니다.")
        return 1

    rows, failed = [], 0
    for n, g in enumerate(games):
        row = {"collected_at": ts, "app_id": g["app_id"], "game_name": g["name"],
               "player_count": "", "status": ""}
        try:
            (result, count), _ = with_retry(lambda: fetch_players(g["app_id"]))
            if result == 1 and isinstance(count, int):
                row.update(player_count=str(count), status="ok")
            else:
                row["status"] = "no_data"  # Steam이 접속자 수를 주지 않는 게임
        except FetchError as e:
            row["status"] = "failed"
            failed += 1
            print(f"- {g['name']}: 실패 ({e.message})")
        rows.append(row)
        if n < len(games) - 1:
            time.sleep(PAUSE)

    append_csv(os.path.join(CCU_DIR, now.strftime("%Y-%m") + ".csv"), FIELDS, rows)
    ok = sum(1 for r in rows if r["status"] == "ok")
    print(f"완료: {len(games)}개 중 성공 {ok}개, 실패 {failed}개")
    return 1 if failed == len(games) else 0  # 전부 실패했을 때만 오류로 표시


if __name__ == "__main__":
    sys.exit(main())
