#!/usr/bin/env python3
"""하루 한 번 실행: 상점 정보, 가격, 리뷰, 태그, 리뷰 추이, 뉴스, 인기 순위를 수집한다.

Steam API 키는 필요 없다. 표준 라이브러리만 사용한다.

data/
  store_daily.csv        게임별 하루 1행: 가격, 할인, 리뷰 요약, 태그, 출시일
  game_info.csv          게임 기본 정보 최신본: 개발사, 배급사, 출시일, 카테고리, 상위 태그
  reviews_daily.csv      리뷰 추천/비추천 수 (최근 30일은 일 단위, 그 이전은 주/월 합계)
  news.csv               공식 뉴스·패치 공지의 제목과 주소 (본문은 저장하지 않음)
  charts_daily.csv       Steam 인기 순위 상위 100 (일별 최고 동접 포함)
  collect_log_store.csv  항목별 성공·실패 기록
  ref/tags.csv           태그 번호 -> 이름 표
"""

import json
import os
import sys
import time
import urllib.parse
from datetime import datetime

from steamlib import (
    DATA_DIR, KST, FetchError, append_csv, get_json, kst_date, kst_datetime,
    read_csv, read_games, utc_date, with_retry, write_csv,
)

STORE_CSV = os.path.join(DATA_DIR, "store_daily.csv")
INFO_CSV = os.path.join(DATA_DIR, "game_info.csv")
REVIEWS_CSV = os.path.join(DATA_DIR, "reviews_daily.csv")
NEWS_CSV = os.path.join(DATA_DIR, "news.csv")
CHARTS_CSV = os.path.join(DATA_DIR, "charts_daily.csv")
LOG_CSV = os.path.join(DATA_DIR, "collect_log_store.csv")
TAGS_CSV = os.path.join(DATA_DIR, "ref", "tags.csv")

BATCH = 20        # 상점 정보를 한 번에 조회하는 게임 수
PAUSE = 0.5       # 게임 사이 대기(초)

STORE_FIELDS = [
    "date", "collected_at", "app_id", "name", "store_status", "is_free",
    "price_final", "price_original", "discount_pct", "discount_end",
    "review_count", "percent_positive", "review_label",
    "review_count_ko", "percent_positive_ko", "review_label_ko",
    "steam_release_date", "tag_ids", "platforms", "steam_deck",
]
INFO_FIELDS = [
    "app_id", "name", "type", "is_free", "developers", "publishers",
    "original_release_date", "steam_release_date", "language_count",
    "category_ids", "top_tags", "first_seen_at", "updated_at",
]
REVIEW_FIELDS = ["app_id", "period", "date", "up", "down", "collected_at"]
NEWS_FIELDS = [
    "first_seen_at", "app_id", "game_name", "gid", "published_at",
    "feedlabel", "feedname", "is_external", "title", "url",
]
CHART_FIELDS = [
    "date", "rank", "app_id", "last_week_rank", "peak_in_game",
    "tracked_name", "collected_at",
]
LOG_FIELDS = ["collected_at", "dataset", "status", "rows", "message"]

BROWSE_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json="
DATA_REQUEST = {
    "include_basic_info": True, "include_release": True, "include_reviews": True,
    "include_tag_count": 20, "include_all_purchase_options": True,
    "include_platforms": True, "include_supported_languages": True,
}


# ---------------------------------------------------------------- 변환 도구

def price_text(cents):
    """Steam 가격(센트 단위 문자열) -> 원 단위 문자열. 값이 없으면 빈 문자열."""
    try:
        v = int(cents) / 100
    except (TypeError, ValueError):
        return ""
    return str(int(v)) if v == int(v) else str(v)


def num(v):
    return "" if v is None else str(v)


def join_names(entries):
    return "|".join(str(e.get("name", "")).strip() for e in (entries or []) if isinstance(e, dict))


# ---------------------------------------------------------------- 태그 이름표

def load_tag_names(today_is_monday):
    """태그 번호->이름 표. 파일이 없거나 월요일이면 새로 받는다."""
    rows = read_csv(TAGS_CSV)
    attempts, note = 1, ""
    if not rows or today_is_monday:
        url = "https://api.steampowered.com/IStoreService/GetTagList/v1/?language=koreana"
        try:
            data, attempts = with_retry(lambda: get_json(url))
            tags = (data.get("response") or {}).get("tags") or []
            if tags:
                rows = [{"tagid": str(t["tagid"]), "name": t.get("name", "")} for t in tags]
                write_csv(TAGS_CSV, ["tagid", "name"], rows)
        except FetchError as e:
            note = f"태그표 갱신 실패(기존 표 사용): {e.message}"
    return {r["tagid"]: r["name"] for r in rows}, len(rows), note


# ---------------------------------------------------------------- 상점 정보

def fetch_store_items(ids):
    payload = {
        "ids": [{"appid": int(i)} for i in ids],
        "context": {"language": "koreana", "country_code": "KR"},
        "data_request": DATA_REQUEST,
    }
    url = BROWSE_URL + urllib.parse.quote(json.dumps(payload, separators=(",", ":")))
    data = get_json(url)
    return (data.get("response") or {}).get("store_items") or []


def store_row(item, name, today, ts):
    rev = item.get("reviews") or {}
    all_lang = rev.get("summary_filtered") or {}
    ko = rev.get("summary_language_specific") or {}
    option = item.get("best_purchase_option") or {}
    discounts = option.get("active_discounts") or [{}]
    plat = item.get("platforms") or {}
    free = bool(item.get("is_free"))
    release = item.get("release") or {}
    final = "0" if free else price_text(option.get("final_price_in_cents"))
    return {
        "date": today, "collected_at": ts, "app_id": str(item.get("id", "")),
        "name": item.get("name") or name, "store_status": num(item.get("success")),
        "is_free": "1" if free else "0",
        "price_final": final,
        # 할인이 없으면 Steam이 원가를 따로 주지 않으므로 판매가와 같게 둔다
        "price_original": "0" if free else (price_text(option.get("original_price_in_cents")) or final),
        "discount_pct": ("0" if free else num(option.get("discount_pct", 0))) if option or free else "",
        "discount_end": kst_date(discounts[0].get("discount_end_date")),
        "review_count": num(all_lang.get("review_count")),
        "percent_positive": num(all_lang.get("percent_positive")),
        "review_label": all_lang.get("review_score_label", ""),
        "review_count_ko": num(ko.get("review_count")),
        "percent_positive_ko": num(ko.get("percent_positive")),
        "review_label_ko": ko.get("review_score_label", ""),
        "steam_release_date": kst_date(release.get("steam_release_date")),
        "tag_ids": "|".join(str(t) for t in (item.get("tagids") or [])),
        "platforms": "|".join(k for k in ("windows", "mac", "linux") if plat.get(k)),
        "steam_deck": num(plat.get("steam_deck_compat_category")),
    }


def info_row(item, tag_names, today):
    bi = item.get("basic_info") or {}
    release = item.get("release") or {}
    cats = item.get("categories") or {}
    cat_ids = sorted({c for v in cats.values() if isinstance(v, list) for c in v})
    langs = [x for x in (item.get("supported_languages") or []) if x.get("supported")]
    top = [tag_names.get(str(t), str(t)) for t in (item.get("tagids") or [])[:10]]
    return {
        "app_id": str(item.get("id", "")), "name": item.get("name", ""),
        "type": num(item.get("type")), "is_free": "1" if item.get("is_free") else "0",
        "developers": join_names(bi.get("developers")),
        "publishers": join_names(bi.get("publishers")),
        "original_release_date": kst_date(release.get("original_release_date")
                                          or release.get("original_steam_release_date")),
        "steam_release_date": kst_date(release.get("steam_release_date")),
        "language_count": str(len(langs)),
        "category_ids": "|".join(str(c) for c in cat_ids),
        "top_tags": "|".join(top), "updated_at": today,
    }


def collect_store(games, names, tag_names, today, ts):
    failed, rows, infos = [], [], {}
    ids = [g["app_id"] for g in games]
    for i in range(0, len(ids), BATCH):
        chunk = ids[i:i + BATCH]
        try:
            items, _ = with_retry(lambda: fetch_store_items(chunk))
        except FetchError as e:
            failed.extend(f"{c}({e.message})" for c in chunk)
            continue
        got = set()
        for item in items:
            app_id = str(item.get("id", ""))
            got.add(app_id)
            rows.append(store_row(item, names.get(app_id, ""), today, ts))
            if item.get("success") == 1:
                infos[app_id] = info_row(item, tag_names, today)
        failed.extend(f"{c}(응답 없음)" for c in chunk if c not in got)
        time.sleep(PAUSE)
    if not rows:
        raise FetchError(1, "상점 정보를 하나도 받지 못함")

    # store_daily: 같은 날 다시 실행하면 해당 게임의 그날 행만 교체
    updated = {r["app_id"] for r in rows}
    keep = [r for r in read_csv(STORE_CSV) if not (r["date"] == today and r["app_id"] in updated)]
    write_csv(STORE_CSV, STORE_FIELDS, keep + rows)

    # game_info: 게임당 1행(최신본). 최초 발견일은 유지
    old = {r["app_id"]: r for r in read_csv(INFO_CSV)}
    for app_id, row in infos.items():
        row["first_seen_at"] = (old.get(app_id) or {}).get("first_seen_at") or today
        old[app_id] = row
    order = {g["app_id"]: n for n, g in enumerate(games)}
    merged = sorted(old.values(), key=lambda r: order.get(r["app_id"], 10 ** 6))
    write_csv(INFO_CSV, INFO_FIELDS, merged)
    return len(rows), failed


# ---------------------------------------------------------------- 리뷰 추이

def fetch_histogram(app_id):
    url = f"https://store.steampowered.com/appreviewhistogram/{app_id}?l=english"
    data = get_json(url)
    if data.get("success") != 1:
        raise ValueError(f"success={data.get('success')}")
    res = data.get("results") or {}
    rollup_type = res.get("rollup_type") or "month"
    out = []
    for period, entries in (("day", res.get("recent")), (rollup_type, res.get("rollups")),
                            ("week", res.get("weeks"))):
        for e in entries or []:
            out.append((period, utc_date(e.get("date")),
                        num(e.get("recommendations_up")), num(e.get("recommendations_down"))))
    return out


def collect_reviews(games, ts):
    table = {(r["app_id"], r["period"], r["date"]): r for r in read_csv(REVIEWS_CSV)}
    failed, got = [], 0
    for n, g in enumerate(games):
        try:
            entries, _ = with_retry(lambda: fetch_histogram(g["app_id"]))
        except FetchError as e:
            failed.append(f"{g['app_id']}({e.message})")
            entries = []
        for period, date, up, down in entries:
            table[(g["app_id"], period, date)] = {
                "app_id": g["app_id"], "period": period, "date": date,
                "up": up, "down": down, "collected_at": ts,
            }
            got += 1
        if n < len(games) - 1:
            time.sleep(PAUSE)
    if got == 0:
        raise FetchError(1, "리뷰 추이를 하나도 받지 못함")
    order = {g["app_id"]: n for n, g in enumerate(games)}
    rows = sorted(table.values(),
                  key=lambda r: (order.get(r["app_id"], 10 ** 6), r["period"], r["date"]))
    write_csv(REVIEWS_CSV, REVIEW_FIELDS, rows)
    return got, failed


# ---------------------------------------------------------------- 뉴스

def fetch_news(app_id):
    url = ("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
           f"?appid={app_id}&count=10&maxlength=1")
    data = get_json(url)
    return (data.get("appnews") or {}).get("newsitems") or []


def collect_news(games, ts):
    seen = {(r["app_id"], r["gid"]) for r in read_csv(NEWS_CSV)}
    new_rows, failed, ok = [], [], 0
    for n, g in enumerate(games):
        try:
            items, _ = with_retry(lambda: fetch_news(g["app_id"]))
            ok += 1
        except FetchError as e:
            failed.append(f"{g['app_id']}({e.message})")
            items = []
        for it in items:
            key = (g["app_id"], str(it.get("gid", "")))
            if key in seen:
                continue
            seen.add(key)
            new_rows.append({
                "first_seen_at": ts, "app_id": g["app_id"], "game_name": g["name"],
                "gid": key[1], "published_at": kst_datetime(it.get("date")),
                "feedlabel": it.get("feedlabel", ""), "feedname": it.get("feedname", ""),
                "is_external": "1" if it.get("is_external_url") else "0",
                "title": (it.get("title") or "").replace("\n", " ").strip(),
                "url": it.get("url", ""),
            })
        if n < len(games) - 1:
            time.sleep(0.3)
    if ok == 0:
        raise FetchError(1, "뉴스를 하나도 받지 못함")
    append_csv(NEWS_CSV, NEWS_FIELDS, new_rows)
    return len(new_rows), failed


# ---------------------------------------------------------------- 인기 순위

def collect_charts(names, ts):
    url = "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/"
    data, _ = with_retry(lambda: get_json(url))
    resp = data.get("response") or {}
    date = utc_date(resp.get("rollup_date"))
    ranks = resp.get("ranks") or []
    if not date or not ranks:
        raise FetchError(1, "인기 순위 응답이 비어 있음")
    if any(r["date"] == date for r in read_csv(CHARTS_CSV)):
        return 0, []  # 이미 받은 날짜
    rows = [{
        "date": date, "rank": num(r.get("rank")), "app_id": num(r.get("appid")),
        "last_week_rank": num(r.get("last_week_rank")), "peak_in_game": num(r.get("peak_in_game")),
        "tracked_name": names.get(str(r.get("appid")), ""), "collected_at": ts,
    } for r in ranks]
    append_csv(CHARTS_CSV, CHART_FIELDS, rows)
    return len(rows), []


# ---------------------------------------------------------------- 실행

def main():
    now = datetime.now(KST)
    today, ts = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M:%S")
    games = read_games()
    if not games:
        print("games.csv 에 수집할 게임이 없습니다.")
        return 1
    names = {g["app_id"]: g["name"] for g in games}
    log, results = [], []  # results: 핵심 항목(상점·리뷰·뉴스·순위)의 결과만 모은다

    def run(dataset, fn, core=True):
        try:
            count, failed = fn()
            status = "partial" if failed else "ok"
            message = ("일부 실패: " + ", ".join(failed[:10])) if failed else ""
        except FetchError as e:
            count, status, message = 0, "failed", e.message
        except Exception as e:  # 예상 못 한 오류도 다른 항목 수집을 막지 않게 한다
            count, status, message = 0, "failed", f"{type(e).__name__}: {e}"
        log.append({"collected_at": ts, "dataset": dataset, "status": status,
                    "rows": count, "message": message})
        if core:
            results.append(status)
        print(f"- {dataset}: {status} ({count}행)" + (f" {message}" if message else ""))

    tag_names = {}

    def tags():
        nonlocal tag_names
        tag_names, n, note = load_tag_names(now.weekday() == 0)
        return n, ([note] if note else [])

    run("tags", tags, core=False)
    run("store", lambda: collect_store(games, names, tag_names, today, ts))
    run("reviews", lambda: collect_reviews(games, ts))
    run("news", lambda: collect_news(games, ts))
    run("charts", lambda: collect_charts(names, ts))

    append_csv(LOG_CSV, LOG_FIELDS, log)
    print(f"\n완료: 핵심 {len(results)}개 항목 중 실패 {results.count('failed')}개")
    return 1 if results.count("failed") == len(results) else 0  # 전부 실패했을 때만 오류로 표시


if __name__ == "__main__":
    sys.exit(main())
