#!/usr/bin/env python3
"""국토교통부 아파트 매매 실거래가 상세 자료(공공데이터포털)를 마포·용산·성동구 단위로 수집한다.

- 환경변수 MOLIT_API_KEY: 공공데이터포털 일반 인증키(Decoding 또는 Encoding 아무거나)
- 결과: data/trades/{LAWD_CD}_{YYYYMM}.json (월별 캐시)
- 최근 RECENT_REFRESH 개월은 매일 다시 받는다(신고 기한 30일, 계약 해제 반영).
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "trades"
ENDPOINT = "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
MONTHS_BACK = int(os.environ.get("MONTHS_BACK", "36"))
RECENT_REFRESH = 3
ROWS = 1000


def months(n):
    today = date.today()
    y, m = today.year, today.month
    for _ in range(n):
        yield f"{y}{m:02d}"
        m -= 1
        if m == 0:
            y, m = y - 1, 12


def text(item, tag):
    el = item.find(tag)
    return el.text.strip() if el is not None and el.text else ""


def call(key, lawd, ymd, page):
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    qs = urllib.parse.urlencode({"LAWD_CD": lawd, "DEAL_YMD": ymd, "pageNo": page, "numOfRows": ROWS})
    url = f"{ENDPOINT}?serviceKey={k}&{qs}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                body = r.read()
            root = ET.fromstring(body)
            code = text(root, "header/resultCode") or text(root, ".//returnReasonCode")
            if code not in ("00", "000"):
                msg = text(root, "header/resultMsg") or text(root, ".//returnAuthMsg")
                raise RuntimeError(f"API error {code}: {msg}")
            return root
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                raise
            print(f"  retry {lawd} {ymd} p{page}: {e}", file=sys.stderr)
            time.sleep(2 * (attempt + 1))


def fetch_month(key, lawd, ymd):
    rows, page = [], 1
    while True:
        root = call(key, lawd, ymd, page)
        items = root.findall(".//items/item")
        for it in items:
            rows.append({
                "aptSeq": text(it, "aptSeq"),
                "aptNm": text(it, "aptNm"),
                "umdNm": text(it, "umdNm"),
                "jibun": text(it, "jibun"),
                "roadNm": text(it, "roadNm"),
                "area": float(text(it, "excluUseAr") or 0),
                "price": int(text(it, "dealAmount").replace(",", "") or 0),  # 만원
                "floor": text(it, "floor"),
                "buildYear": int(text(it, "buildYear") or 0),
                "date": f"{text(it, 'dealYear')}-{int(text(it, 'dealMonth') or 0):02d}-{int(text(it, 'dealDay') or 0):02d}",
                "cancelled": text(it, "cdealType") == "O",
                "dealingGbn": text(it, "dealingGbn"),
            })
        total = int(text(root, ".//totalCount") or 0)
        if page * ROWS >= total or not items:
            return rows
        page += 1


def main():
    key = os.environ.get("MOLIT_API_KEY", "").strip()
    if not key:
        sys.exit("MOLIT_API_KEY 환경변수가 없습니다.")
    areas = json.loads((ROOT / "config" / "areas.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    ms = list(months(MONTHS_BACK))
    recent = set(ms[:RECENT_REFRESH])
    failures = 0
    for lawd, gu in {**areas["districts"], **{k: v for k, v in {**areas.get("watch_districts", {}), **areas.get("trend_districts", {})}.items() if not k.startswith("_")}}.items():
        for ymd in ms:
            f = OUT / f"{lawd}_{ymd}.json"
            if f.exists() and ymd not in recent:
                continue
            try:
                rows = fetch_month(key, lawd, ymd)
            except Exception as e:  # noqa: BLE001  API 장애 시 기존 데이터로 계속 진행
                print(f"::warning::{gu} {ymd} 수집 실패({e}). 기존 데이터를 그대로 씁니다.")
                failures += 1
                if failures >= 3:
                    print("::warning::국토부 API 응답이 계속 없어 이번 실행은 기존 데이터로 진행합니다.")
                    return
                continue
            f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            print(f"{gu} {ymd}: {len(rows)}건")
            time.sleep(0.2)
    if failures:
        print(f"수집 실패 {failures}건 (다음 실행에서 다시 시도)")


if __name__ == "__main__":
    main()
