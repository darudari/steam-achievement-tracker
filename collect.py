#!/usr/bin/env python3
"""Steam 업적 달성률 수집기.

games.csv 에 적힌 게임마다
  1) 전 세계 업적 달성률 (API 키 불필요)
  2) 업적 이름·설명·숨김 여부·아이콘 (STEAM_API_KEY 필요, 없으면 건너뜀)
을 가져와 data/ 폴더의 CSV 파일에 쌓는다.

data/
  snapshots/YYYY-MM-DD.csv   그날 수집한 달성률 (하루 파일 1개, 한국 시간 기준)
  achievements.csv           업적 목록 + 최초 관측일·마지막 확인일·활성 여부
  changes.csv                신규/사라짐/재등장/이름·설명 변경 기록
  collect_log.csv            게임별 수집 성공·실패 기록 (변화가 없어도 항상 기록)

표준 라이브러리만 사용한다. 따로 설치할 것이 없다.
"""

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# 한국은 서머타임이 없어 UTC+9 고정. (ZoneInfo("Asia/Seoul")은 Windows에서 별도 패키지 없이는 오류가 난다)
KST = timezone(timedelta(hours=9), "KST")
ROOT = os.path.dirname(os.path.abspath(__file__))
GAMES_CSV = os.path.join(ROOT, "games.csv")
AUTO_CSV = os.path.join(ROOT, "games_auto.csv")  # 인기 순위로 자동 추가 (update_auto.py)
DATA_DIR = os.path.join(ROOT, "data")
SNAP_DIR = os.path.join(DATA_DIR, "snapshots")
ACH_CSV = os.path.join(DATA_DIR, "achievements.csv")
CHANGES_CSV = os.path.join(DATA_DIR, "changes.csv")
LOG_CSV = os.path.join(DATA_DIR, "collect_log.csv")

API_KEY = os.environ.get("STEAM_API_KEY", "").strip()
MAX_ATTEMPTS = 3      # 실패 시 최대 시도 횟수
TIMEOUT = 30          # 요청 1회 제한 시간(초)
PAUSE = 1.0           # 게임 사이 대기(초)

SNAP_FIELDS = ["collected_at", "app_id", "achievement_id", "percent"]
ACH_FIELDS = [
    "app_id", "achievement_id", "display_name", "description", "hidden",
    "icon_url", "first_seen_at", "last_seen_at", "active",
]
CHANGE_FIELDS = [
    "detected_at", "app_id", "game_name", "achievement_id",
    "change_type", "old_value", "new_value",
]
LOG_FIELDS = [
    "collected_at", "app_id", "game_name", "status",
    "attempts", "achievement_count", "message",
]


# ---------------------------------------------------------------- 예외

class HttpError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retryable = status == 429 or status >= 500


class NoAchievements(Exception):
    """업적이 없거나 달성률이 공개되지 않은 게임."""


class CollectError(Exception):
    def __init__(self, attempts, message):
        super().__init__(message)
        self.attempts = attempts
        self.message = message


# ---------------------------------------------------------------- 유틸

def clean(text):
    """로그에 API 키가 남지 않도록 가린다."""
    text = str(text)
    return text.replace(API_KEY, "***") if API_KEY else text


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "steam-achievement-tracker/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            # parse_float=str: 달성률을 Steam이 준 문자 그대로(정밀도 유지) 보관한다.
            return json.loads(resp.read().decode("utf-8"), parse_float=str)
    except urllib.error.HTTPError as e:
        raise HttpError(e.code) from None


def with_retry(fn):
    """fn()을 최대 MAX_ATTEMPTS번 시도. 성공하면 (결과, 시도횟수)."""
    last = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = 3 * attempt
        try:
            return fn(), attempt
        except NoAchievements:
            raise
        except HttpError as e:
            last = str(e)
            if not e.retryable:
                raise CollectError(attempt, last) from None
            if e.status == 429:
                wait = 15 * attempt
        except (OSError, ValueError) as e:  # 네트워크 오류, 시간 초과, JSON 오류
            last = clean(f"{type(e).__name__}: {e}")
        if attempt < MAX_ATTEMPTS:
            time.sleep(wait)
    raise CollectError(MAX_ATTEMPTS, last)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


# ---------------------------------------------------------------- Steam API

def fetch_percentages(app_id):
    """{업적ID: 달성률(문자열)} 반환. 업적이 없으면 NoAchievements."""
    url = (
        "https://api.steampowered.com/ISteamUserStats/"
        f"GetGlobalAchievementPercentagesForApp/v0002/?gameid={app_id}&format=json"
    )
    try:
        data = get_json(url)
    except HttpError as e:
        if e.status == 403:  # 업적이 없는 게임은 403을 돌려준다
            raise NoAchievements() from None
        raise
    items = (data.get("achievementpercentages") or {}).get("achievements") or []
    if not items:
        raise NoAchievements()
    return {str(i["name"]): str(i["percent"]) for i in items}


def fetch_schema(app_id):
    """{업적ID: {display_name, description, hidden, icon_url}} 반환. 키가 없으면 None."""
    if not API_KEY:
        return None
    query = urllib.parse.urlencode({"key": API_KEY, "appid": app_id, "l": "koreana"})
    url = f"https://api.steampowered.com/ISteamUserStats/GetSchemaForGame/v2/?{query}"
    data = get_json(url)
    items = ((data.get("game") or {}).get("availableGameStats") or {}).get("achievements") or []
    return {
        str(i["name"]): {
            "display_name": i.get("displayName", "") or "",
            "description": i.get("description", "") or "",
            "hidden": str(i.get("hidden", "")),
            "icon_url": i.get("icon", "") or "",
        }
        for i in items
    }


# ---------------------------------------------------------------- 본 처리

def read_games():
    """지정 목록(games.csv) + 자동 목록(games_auto.csv 중 active=1). 같은 게임은 한 번만."""
    games, seen = [], set()
    auto = [r for r in read_csv(AUTO_CSV) if r.get("active") == "1"]
    for row in read_csv(GAMES_CSV) + auto:
        app_id = (row.get("app_id") or "").strip()
        name = (row.get("name") or "").strip()
        if app_id.isdigit() and app_id not in seen:
            seen.add(app_id)
            games.append({"app_id": app_id, "name": name})
    return games


def apply_game(app_id, name, percents, schema, today, ts, existing, changes):
    """업적 목록(existing)을 갱신하고 변경 사항을 changes에 추가."""
    baseline = not existing  # 이 게임을 처음 수집하는 날: 전부 '신규'로 기록하지 않는다

    def change(aid, kind, old="", new=""):
        changes.append({
            "detected_at": ts, "app_id": app_id, "game_name": name,
            "achievement_id": aid, "change_type": kind,
            "old_value": old, "new_value": new,
        })

    for aid in percents:
        meta = schema.get(aid) if schema else None
        row = existing.get(aid)
        if row is None:
            row = {
                "app_id": app_id, "achievement_id": aid,
                "display_name": "", "description": "", "hidden": "", "icon_url": "",
                "first_seen_at": today, "last_seen_at": today, "active": "1",
            }
            existing[aid] = row
            if not baseline:
                change(aid, "added", "", (meta or {}).get("display_name") or aid)
        else:
            prev_seen = row.get("last_seen_at", "")
            row["last_seen_at"] = today
            if row["active"] == "0":
                row["active"] = "1"
                change(aid, "reappeared", prev_seen, "")
        if meta:
            for field, kind in (("display_name", "name_changed"),
                                ("description", "description_changed")):
                old, new = row.get(field, ""), meta[field]
                if new and old and old != new:
                    change(aid, kind, old, new)
                if new:
                    row[field] = new
            for field in ("hidden", "icon_url"):
                if meta[field]:
                    row[field] = meta[field]

    for aid, row in existing.items():
        if aid not in percents and row["active"] == "1":
            row["active"] = "0"
            change(aid, "disappeared", row.get("last_seen_at", ""), "")


def main():
    sys.stdout.reconfigure(errors="replace")  # 한글 Windows 콘솔(cp949)에 없는 문자가 든 게임 이름도 출력되게
    now = datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    ts = now.strftime("%Y-%m-%d %H:%M:%S")

    games = read_games()
    if not games:
        print("games.csv 에 수집할 게임이 없습니다.")
        return 1
    if not API_KEY:
        print("[안내] STEAM_API_KEY 가 없어 업적 이름·설명 수집은 건너뜁니다 (달성률은 수집).")

    snap_path = os.path.join(SNAP_DIR, f"{today}.csv")
    snap_by_app = {}
    for r in read_csv(snap_path):  # 같은 날 다시 실행하면 해당 게임만 덮어쓴다
        snap_by_app.setdefault(r["app_id"], []).append(r)

    master = {}
    for r in read_csv(ACH_CSV):
        master.setdefault(r["app_id"], {})[r["achievement_id"]] = r

    changes = read_csv(CHANGES_CSV)
    log = read_csv(LOG_CSV)
    failed = 0

    for idx, g in enumerate(games):
        app_id, name = g["app_id"], g["name"]
        entry = {"collected_at": ts, "app_id": app_id, "game_name": name,
                 "status": "", "attempts": 1, "achievement_count": 0, "message": ""}
        existing = master.setdefault(app_id, {})
        try:
            percents, attempts = with_retry(lambda: fetch_percentages(app_id))
        except NoAchievements:
            entry["status"] = "no_achievements"
            if any(r["active"] == "1" for r in existing.values()):
                entry["message"] = "이전에는 업적이 있었는데 지금은 조회되지 않음 - 확인 필요"
            print(f"- {name}: 업적 없음")
        except CollectError as e:
            entry.update(status="failed", attempts=e.attempts, message=clean(e.message))
            failed += 1
            print(f"- {name}: 실패 ({e.message})")
        else:
            entry.update(status="ok", attempts=attempts, achievement_count=len(percents))
            schema, note = None, ""
            if API_KEY:
                try:
                    schema, _ = with_retry(lambda: fetch_schema(app_id))
                except CollectError as e:
                    note = f"업적 이름·설명 수집 실패: {clean(e.message)}"
            snap_by_app[app_id] = [
                {"collected_at": ts, "app_id": app_id, "achievement_id": aid, "percent": pct}
                for aid, pct in percents.items()
            ]
            apply_game(app_id, name, percents, schema, today, ts, existing, changes)
            entry["message"] = note
            print(f"- {name}: 업적 {len(percents)}개 수집" + (f" ({note})" if note else ""))
        log.append(entry)
        if idx < len(games) - 1:
            time.sleep(PAUSE)

    snap_rows = [r for rows in snap_by_app.values() for r in rows]
    if snap_rows:
        write_csv(snap_path, SNAP_FIELDS, snap_rows)
    ach_rows = sorted(
        (r for per_app in master.values() for r in per_app.values()),
        key=lambda r: (int(r["app_id"]), r["achievement_id"]),
    )
    write_csv(ACH_CSV, ACH_FIELDS, ach_rows)
    write_csv(CHANGES_CSV, CHANGE_FIELDS, changes)
    write_csv(LOG_CSV, LOG_FIELDS, log)

    print(f"\n완료: 전체 {len(games)}개 중 실패 {failed}개")
    return 1 if failed == len(games) else 0  # 전부 실패했을 때만 오류로 표시


if __name__ == "__main__":
    sys.exit(main())
