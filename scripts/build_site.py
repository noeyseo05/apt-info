#!/usr/bin/env python3
"""수집한 실거래 데이터를 단지·평형 단위로 묶고, 조건 필터와 가산점을 적용해 site/data.json 을 만든다.

- 환경변수 KAKAO_REST_KEY 가 있으면 단지 좌표와 근처 지하철역을 카카오 로컬 API로 찾아
  도보 시간·출퇴근 시간을 단지별로 계산한다(결과는 data/geo_cache.json 에 저장).
  없으면 config/areas.json 의 동 단위 추정값을 쓴다.
"""
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
WALK_M_PER_MIN = 67      # 시속 약 4km
ROUTE_FACTOR = 1.3       # 직선거리 → 실제 보행거리 보정


def load_json(p, default=None):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


# ---------- 카카오 로컬 API (선택) ----------
def kakao(path, params, key):
    url = f"https://dapi.kakao.com{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"KakaoAK {key}"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def station_name(place_name):
    # "공덕역 5호선" -> "공덕"
    return re.sub(r"역.*$", "", place_name.split(" ")[0])


def geocode(group, key, stations_table):
    q = f"서울 {group['gu']} {group['umdNm']} {group['jibun']}".strip()
    res = kakao("/v2/local/search/address.json", {"query": q}, key)
    if not res.get("documents"):
        res = kakao("/v2/local/search/keyword.json", {"query": f"{group['gu']} {group['aptNm']} 아파트"}, key)
    if not res.get("documents"):
        return None
    x, y = res["documents"][0]["x"], res["documents"][0]["y"]
    st = kakao("/v2/local/search/category.json",
               {"category_group_code": "SW8", "x": x, "y": y, "radius": 2000, "sort": "distance"}, key)
    stations = []
    seen = set()
    for d in st.get("documents", []):
        name = station_name(d["place_name"])
        if name in seen:
            continue
        seen.add(name)
        walk = round(int(d["distance"]) * ROUTE_FACTOR / WALK_M_PER_MIN)
        stations.append({"name": name, "line": d["place_name"], "walk": walk,
                         "ride": stations_table.get(name)})
    return {"x": x, "y": y, "stations": stations[:5]}


# ---------- 점수 ----------
def band_score(value, bands):
    for limit, pts in bands:
        if value <= limit:
            return pts
    return 0


def size_score(area, bands):
    for (lo, hi), pts in bands:
        if lo <= area <= hi:
            return pts
    return 0


def score(item, cfg):
    w = cfg["weights"]
    s = {
        "station": band_score(item["walk"], w["station"]["bands"]),
        "flat": round(item["flat"] * w["flat"]["max"], 1),
        "size": size_score(item["area"], w["size"]["bands"]),
        "price": round(min(w["price"]["max"], max(0, (cfg["filters"]["max_price_manwon"] - item["price"]) / 50000 * w["price"]["max"])), 1),
        "commute": band_score(item["commute"], w["commute"]["bands"]),
        "age": band_score(item["age"], w["age"]["bands"]),
    }
    return s, round(sum(s.values()), 1)


def monthly(trades):
    by = defaultdict(list)
    for t in trades:
        by[t["date"][:7]].append(t["price"])
    return [{"m": m, "median": int(statistics.median(v)), "n": len(v)} for m, v in sorted(by.items())]


def main():
    cfg = load_json(ROOT / "config" / "scoring.json")
    areas = load_json(ROOT / "config" / "areas.json")
    f = cfg["filters"]
    rides = {k: v for k, v in areas["station_to_yangjae_min"].items() if not k.startswith("_")}
    lawd_to_gu = areas["districts"]
    this_year = date.today().year
    cutoff = (date.today() - timedelta(days=30 * f["recent_months_for_price"])).isoformat()

    trades = []
    for p in sorted((ROOT / "data" / "trades").glob("*.json")):
        gu = lawd_to_gu.get(p.stem.split("_")[0])
        for t in load_json(p, []):
            if t.get("cancelled") or not t.get("price"):
                continue
            t["gu"] = gu
            trades.append(t)
    if not trades:
        sys.exit("data/trades 에 데이터가 없습니다. fetch_trades.py 를 먼저 실행하세요.")

    # 구별 추세(59~85㎡)
    district = {}
    for gu in lawd_to_gu.values():
        sub = [t for t in trades if t["gu"] == gu and f["min_area_m2"] <= t["area"] <= f["max_area_m2"]]
        district[gu] = monthly(sub)

    # 단지 x 평형(전용면적 반올림) 그룹
    groups = defaultdict(list)
    for t in trades:
        cid = t.get("aptSeq") or f"{t['gu']}|{t['umdNm']}|{t['aptNm']}"
        groups[(cid, round(t["area"]))].append(t)

    kakao_key = os.environ.get("KAKAO_REST_KEY", "").strip()
    geo_path = ROOT / "data" / "geo_cache.json"
    geo = load_json(geo_path, {})

    items, excluded = [], defaultdict(int)
    for (cid, area_i), ts in groups.items():
        ts.sort(key=lambda t: t["date"])
        last = ts[-1]
        area = round(statistics.median(t["area"] for t in ts), 2)
        if not (f["min_area_m2"] <= area <= f["max_area_m2"]):
            continue  # 평형 조건 밖은 집계하지 않음
        recent = [t for t in ts if t["date"] >= cutoff]
        if not recent:
            excluded["최근 거래 없음"] += 1
            continue
        price = recent[-1]["price"]
        age = this_year - last["buildYear"] if last["buildYear"] else 99
        if price > f["max_price_manwon"]:
            excluded["15억 초과"] += 1
            continue
        if age > f["max_age_years"]:
            excluded["연식 초과"] += 1
            continue

        dong = areas["dongs"].get(last["gu"], {}).get(last["umdNm"], areas["default_dong"])
        base = {"gu": last["gu"], "umdNm": last["umdNm"], "jibun": last["jibun"], "aptNm": last["aptNm"]}
        g = geo.get(cid)
        if g is None and kakao_key:
            try:
                g = geocode(base, kakao_key, rides)
                geo[cid] = g
            except Exception as e:  # noqa: BLE001
                print(f"geocode 실패 {base['aptNm']}: {e}", file=sys.stderr)
        source = "추정(동 단위)"
        near = None
        if g and g.get("stations"):
            near = g["stations"][0]
            best = min((s for s in g["stations"] if s["ride"] is not None),
                       key=lambda s: s["walk"] + s["ride"], default=None)
            walk, station = near["walk"], near["name"]
            commute = (best["walk"] + best["ride"]) if best else None
            commute_via = best["name"] if best else None
            source = "카카오 지도 거리 기반"
        else:
            walk, station = dong["walk"], dong["station"]
            ride = rides.get(station) if station else None
            commute = walk + ride if ride is not None else None
            commute_via = station
        if commute is None:
            commute = 99
        if commute > f["max_commute_min"]:
            excluded["출퇴근 60분 초과"] += 1
            continue

        item = {
            "id": f"{cid}_{area_i}",
            **base,
            "area": area,
            "pyeong": round(area / 3.3058, 1),
            "buildYear": last["buildYear"],
            "age": age,
            "price": price,
            "priceDate": recent[-1]["date"],
            "recentMedian": int(statistics.median(t["price"] for t in recent)),
            "recentCount": len(recent),
            "station": station,
            "walk": walk,
            "commute": commute,
            "commuteVia": commute_via,
            "flat": dong["flat"],
            "locSource": source,
            "monthly": monthly(ts),
            "trades": [{"d": t["date"], "p": t["price"], "f": t["floor"]} for t in ts[-30:]],
        }
        item["scores"], item["total"] = score(item, cfg)
        items.append(item)

    items.sort(key=lambda i: -i["total"])
    if kakao_key:
        geo_path.write_text(json.dumps(geo, ensure_ascii=False, indent=1), encoding="utf-8")

    latest_trade = max(t["date"] for t in trades)
    out = {
        "generatedAt": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "latestTradeDate": latest_trade,
        "tradeCount": len(trades),
        "config": cfg,
        "excluded": excluded,
        "district": district,
        "items": items,
    }
    (ROOT / "site" / "data.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"후보 {len(items)}개 (거래 {len(trades)}건, 최신 거래일 {latest_trade}), 제외: {dict(excluded)}")


if __name__ == "__main__":
    main()
