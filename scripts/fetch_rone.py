#!/usr/bin/env python3
"""한국부동산원 R-ONE 공식 통계: (월) 지역별 매매지수_아파트 중 서울과 서울 25개 구.

- 환경변수 REB_API_KEY: R-ONE Open API 인증키
- 결과: data/rone_index.json  {"fetched": ..., "series": {"서울": [{"m": "2026-11", "v": 101.2}, ...], "마포구": [...]}}
"""
import json
import re
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "rone_index.json"
URL = "https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do"
STATBL = "A_2024_00178"  # (월) 지역별 매매지수_아파트 (시도 단위: 서울)
WEEKLY = "T244183132827305"  # (주) 매매가격지수_아파트 (시군구 단위: 서울 25개 구)
PAGE = 1000


def get(params):
    q = urllib.parse.urlencode(params)
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{URL}?{q}", timeout=60) as r:
                body = json.loads(r.read().decode("utf-8"))
            if "SttsApiTblData" not in body:  # 오류 응답: {"RESULT": {"CODE": ..., "MESSAGE": ...}}
                raise RuntimeError(json.dumps(body, ensure_ascii=False)[:300])
            return body["SttsApiTblData"]
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(params.get("KEY", "?"), "***")
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(last)


def fetch_all(key, statbl, cycle, start):
    rows, page, total = [], 1, None
    while total is None or len(rows) < total:
        body = get({"KEY": key, "Type": "json", "pIndex": page, "pSize": PAGE, "STATBL_ID": statbl,
                    "DTACYCLE_CD": cycle, "START_WRTTIME": start})
        total = int(body[0]["head"][0]["list_total_count"])
        chunk = body[1]["row"] if total else []
        if not chunk:
            break
        rows += chunk
        page += 1
    return rows


CACHE = ROOT / "data" / "rone_weekly.json"


def _ym(r):
    m = re.search(r"(20\d{2})\D{0,3}(\d{1,2})", str(r.get("WRTTIME_DESC") or ""))
    wid = str(r.get("WRTTIME_IDTFR_ID", ""))
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    return f"{wid[:4]}-{wid[4:6]}" if len(wid) == 8 else None


def weekly_gu(key, start_year):
    """주간 지수에서 서울 각 구만 받는다. 표 전체는 너무 커서, 구별 분류 ID(CLS_ID)를 한 번 찾아 두고
    구마다 따로 요청한다. 받은 값은 data/rone_weekly.json 에 쌓아 두고 다음부터는 올해 것만 다시 받는다.
    달마다 그달 마지막 주 값을 그달 값으로 쓴다."""
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    cls, data = cache.setdefault("cls", {}), cache.setdefault("data", {})
    year = date.today().year
    if len(cls) < 25 or "서울" not in cls:
        t0 = time.time()
        body = get({"KEY": key, "Type": "json", "pIndex": 1, "pSize": PAGE, "STATBL_ID": WEEKLY,
                    "DTACYCLE_CD": "WK", "START_WRTTIME": str(year)})
        rows = body[1]["row"] if len(body) > 1 else []
        for r in rows:
            parts = (r.get("CLS_FULLNM") or "").replace(" ", "").split(">")
            if parts[0] == "서울" and len(parts) > 1 and parts[-1].endswith("구"):
                cls[parts[-1]] = r["CLS_ID"]
            elif parts == ["서울"]:
                cls["서울"] = r["CLS_ID"]
        if "서울" not in cls:
            cls["서울"] = None  # 표에 서울 전체 행이 없으면 다음부터 다시 찾지 않는다
        print(f"구 분류 ID {len(cls)}개 확인 ({time.time() - t0:.1f}초), 예시 행:",
              [{k: r.get(k) for k in ("CLS_ID", "CLS_FULLNM", "WRTTIME_IDTFR_ID", "WRTTIME_DESC", "DTA_VAL")} for r in rows[:2]])
    failed = []
    for gu, cid in sorted(cls.items()):
        if not cid:
            continue
        try:
            _fetch_gu(key, gu, cid, data, start_year, year)
        except Exception as e:  # noqa: BLE001  한 구가 실패해도 나머지와 저장된 값은 쓴다
            failed.append(gu)
            print(f"  {gu}: 실패, 저장된 값 사용 ({e})", flush=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    if failed:
        print(f"::warning::주간 구별 지수 {len(failed)}개 구는 이번에 못 받아 저장된 값을 씀: {', '.join(failed)}")
    return monthly(data)


def monthly(data):
    out = {}
    for gu, have in data.items():
        d = {}
        for wid in sorted(have):
            ym, v = have[wid][:2]
            d[ym] = v  # 같은 달은 나중 주가 덮어씀 = 월말 값
        out[gu] = d
    return out


def _fetch_gu(key, gu, cid, data, start_year, year):
    have = data.setdefault(gu, {})
    first = min((v[0] for v in have.values()), default="9999")
    start = str(year) if first[:4] <= str(start_year) else str(start_year)
    t0 = time.time()
    rows = []
    page = 1
    while True:
        body = get({"KEY": key, "Type": "json", "pIndex": page, "pSize": PAGE, "STATBL_ID": WEEKLY,
                    "DTACYCLE_CD": "WK", "START_WRTTIME": start, "CLS_ID": cid})
        total = int(body[0]["head"][0]["list_total_count"])
        chunk = body[1]["row"] if total and len(body) > 1 else []
        rows += chunk
        if not chunk or len(rows) >= total:
            break
        page += 1
    for r in rows:
        ym = _ym(r)
        try:
            v = float(r["DTA_VAL"])
        except (KeyError, TypeError, ValueError):
            continue
        if ym:
            have[str(r.get("WRTTIME_IDTFR_ID"))] = [ym, v, str(r.get("WRTTIME_DESC") or "")[:10]]
    print(f"  {gu}: {len(rows)}행 ({time.time() - t0:.1f}초)", flush=True)


def main():
    key = os.environ.get("REB_API_KEY", "").strip()
    if not key:
        print("::warning::REB_API_KEY 가 없어 공식 지수를 건너뜁니다.")
        return
    start = date.today().replace(day=1)
    start = f"{start.year - 3}{start.month:02d}"
    rows = fetch_all(key, STATBL, "MM", start)
    series = {}
    for r in rows:
        full = (r.get("CLS_FULLNM") or r.get("CLS_NM") or "").replace(" ", "")
        parts = full.split(">")
        if not parts or parts[0] != "서울":
            continue
        name = "서울" if len(parts) == 1 else parts[-1]
        if name != "서울" and not name.endswith("구"):
            continue  # 강북지역·도심권 같은 권역은 뺀다
        p = str(r.get("WRTTIME_IDTFR_ID", ""))
        try:
            v = float(r["DTA_VAL"])
        except (KeyError, TypeError, ValueError):
            continue
        series.setdefault(name, {})[f"{p[:4]}-{p[4:6]}"] = v
    if "서울" not in series:
        sys.exit(f"서울 지수를 찾지 못했어요 (받은 행 {len(rows)}개, 예: {rows[:1]})")
    save(series)
    try:
        for g, d in weekly_gu(key, int(start[:4])).items():
            series.setdefault(g, d)
    except Exception as e:  # noqa: BLE001  구 단위 실패해도 서울 지수는 쓴다
        print(f"::warning::주간 구별 지수 실패, 저장된 값 사용: {e}")
        if CACHE.exists():
            for g, d in monthly(json.loads(CACHE.read_text(encoding="utf-8")).get("data", {})).items():
                series.setdefault(g, d)
    save(series)


def save(series):
    out = {"fetched": date.today().isoformat(), "table": "(월) 지역별 매매지수_아파트 · 구별은 (주) 매매가격지수의 월말 값",
           "series": {k: [{"m": m, "v": v} for m, v in sorted(d.items())] for k, d in series.items()}}
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"R-ONE 지수 저장: {len(series)}개 지역, 서울 최신 {out['series']['서울'][-1]}", flush=True)


if __name__ == "__main__":
    main()
