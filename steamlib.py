"""공용 도구: 요청, 재시도, CSV 읽기/쓰기.

collect_store.py, collect_ccu.py, ccu_summary.py 가 함께 쓴다.
표준 라이브러리만 사용한다.
"""

import csv
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

# 한국은 서머타임이 없어 UTC+9 고정. (ZoneInfo("Asia/Seoul")은 Windows에서 별도 패키지 없이는 오류가 난다)
KST = timezone(timedelta(hours=9), "KST")
ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
GAMES_CSV = os.path.join(ROOT, "games.csv")
AUTO_CSV = os.path.join(ROOT, "games_auto.csv")  # 인기 순위로 자동 추가 (update_auto.py)

MAX_ATTEMPTS = 3   # 실패 시 최대 시도 횟수
TIMEOUT = 30       # 요청 1회 제한 시간(초)


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retryable = status == 429 or status >= 500


class FetchError(Exception):
    """재시도를 모두 썼거나 재시도해도 소용없는 오류."""

    def __init__(self, attempts, message):
        super().__init__(message)
        self.attempts = attempts
        self.message = message


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "steam-achievement-tracker/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise HttpError(e.code) from None


def with_retry(fn):
    """fn()을 최대 MAX_ATTEMPTS번 시도. 성공하면 (결과, 시도횟수), 끝내 실패하면 FetchError."""
    last = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = 3 * attempt
        try:
            return fn(), attempt
        except HttpError as e:
            last = str(e)
            if not e.retryable:
                raise FetchError(attempt, last) from None
            if e.status == 429:
                wait = 15 * attempt
        except (OSError, ValueError) as e:  # 네트워크 오류, 시간 초과, JSON 오류
            last = f"{type(e).__name__}: {e}"
        if attempt < MAX_ATTEMPTS:
            time.sleep(wait)
    raise FetchError(MAX_ATTEMPTS, last)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    """파일 전체를 새로 쓴다. (쓰는 도중 끊겨도 기존 파일이 깨지지 않게 임시 파일 사용)"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def append_csv(path, fields, rows):
    """파일 끝에 행을 덧붙인다. 파일이 없으면 머리글부터 만든다."""
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    is_new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8-sig" if is_new else "utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if is_new:
            w.writeheader()
        w.writerows(rows)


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


def kst_date(ts):
    """유닉스 시각 -> 한국 시간 날짜(YYYY-MM-DD). 값이 없으면 빈 문자열."""
    try:
        return datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def kst_datetime(ts):
    try:
        return datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return ""


def utc_date(ts):
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""
