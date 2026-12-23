#!/usr/bin/env python3
"""한국부동산원 R-ONE 공식 통계: (월) 지역별 매매지수_아파트 중 서울과 서울 25개 구.

- 환경변수 REB_API_KEY: R-ONE Open API 인증키
- 결과: data/rone_index.json  {"fetched": ..., "series": {"서울": [{"m": "2026-11", "v": 101.2}, ...], "마포구": [...]}}
"""
import json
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
STATBL = "A_2024_00178"  # (월) 지역별 매매지수_아파트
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


def main():
    key = os.environ.get("REB_API_KEY", "").strip()
    if not key:
        print("::warning::REB_API_KEY 가 없어 공식 지수를 건너뜁니다.")
        return
    start = date.today().replace(day=1)
    start = f"{start.year - 3}{start.month:02d}"
    rows, page, total = [], 1, None
    while total is None or len(rows) < total:
        body = get({"KEY": key, "Type": "json", "pIndex": page, "pSize": PAGE, "STATBL_ID": STATBL,
                    "DTACYCLE_CD": "MM", "START_WRTTIME": start})
        total = int(body[0]["head"][0]["list_total_count"])
        chunk = body[1]["row"] if total else []
        if not chunk:
            break
        rows += chunk
        page += 1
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
    out = {"fetched": date.today().isoformat(), "table": "(월) 지역별 매매지수_아파트",
           "series": {k: [{"m": m, "v": v} for m, v in sorted(d.items())] for k, d in series.items()}}
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"R-ONE 지수: {len(rows)}행, 서울 포함 {len(series)}개 지역, 최신 {out['series']['서울'][-1]}")


if __name__ == "__main__":
    main()
