#!/usr/bin/env python3
"""수집한 실거래 데이터를 단지·평형 단위로 묶고, 조건 필터와 가산점을 적용해 site/data.json 을 만든다.

- 환경변수 KAKAO_REST_KEY 가 있으면 단지 좌표와 근처 지하철역을 카카오 로컬 API로 찾아
  도보 시간·출퇴근 시간을 단지별로 계산한다(결과는 data/geo_cache.json 에 저장).
  없으면 config/areas.json 의 동 단위 추정값을 쓴다.
"""
import difflib
import json
import os
import re
import statistics
import sys
import urllib.error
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
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from None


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
        "price": price_score(item["price"], {**w["price"], "target": cfg["filters"]["target_price_manwon"], "cap": cfg["filters"]["max_price_manwon"]}),
        "commute": band_score(item["commute"], w["commute"]["bands"]),
        "age": band_score(item["age"], w["age"]["bands"]),
        "builder": item["builderPoints"],
    }
    return s, round(sum(s.values()), 1)


def price_score(price, w):
    lo, zero = w["sweet_min_manwon"], w["zero_at_manwon"]
    target, cap = w["target"], w["cap"]
    if price > target:  # 15억 초과~16.5억: 허용하되 감점
        over = (price - target) / (cap - target)
        return round(w["max"] - over * (w["max"] - w["over_target_min_points"]), 1)
    if price >= lo:
        return w["max"]
    return round(max(0, (price - zero) / (lo - zero) * w["max"]), 1)


# ---------- 단지 정보(세대수·시공사) 매칭 ----------
def norm(name):
    name = re.sub(r"\(.*?\)|아파트|apt|APT|\s|[-·,.]", "", name or "")
    return name.lower()


def build_complex_index(complexes):
    idx = defaultdict(list)
    for c in complexes.values():
        idx[(c.get("gu"), c.get("dong"))].append(c)
        idx[(c.get("gu"), None)].append(c)
    return idx


def core(name, dong):
    """비교용 핵심 이름: 동 이름, 차수 표기, 흔한 접두어를 뺀다. '삼성래미안2' -> '래미안2', '래미안상도2차' -> '래미안2'"""
    n = norm(name)
    stem = re.sub(r"(\d+가)?동$|\d*동$|\d+가$", "", dong or "")
    for w in filter(None, [stem, "삼성", "단지", "차", "제"]):
        n = n.replace(w, "")
    return n


def match_complex(gu, dong, apt_name, build_year, idx, overrides):
    key = f"{gu}|{dong}|{apt_name}"
    if key in overrides:
        return overrides[key]
    if apt_name in overrides:
        return overrides[apt_name]
    n, k = norm(apt_name), core(apt_name, dong)
    best, best_score = None, 0.0
    # 1) 같은 동 안에서 이름 유사도로 찾기
    for c in idx.get((gu, dong), []):
        cn, ck = norm(c.get("name")), core(c.get("name"), dong)
        if not cn:
            continue
        if cn == n or (ck and ck == k):
            sc = 1.0
        elif n in cn or cn in n:
            sc = 0.85
        else:
            sc = max(difflib.SequenceMatcher(None, n, cn).ratio(), difflib.SequenceMatcher(None, k, ck).ratio())
        y = (c.get("useDate") or "")[:4]
        if y.isdigit() and build_year:
            sc += 0.1 if abs(int(y) - build_year) <= 1 else -0.1
        if sc > best_score:
            best, best_score = c, sc
    if best_score >= 0.75:
        return best
    # 2) 동이 다르게 적힌 경우: 이름이 완전히 같을 때만 인정
    for c in idx.get((gu, None), []):
        if norm(c.get("name")) == n:
            return c
    return None


def builder_grade(builder, cfg):
    if not builder:
        return None, 0
    for tier in ("tier1", "tier2"):
        if any(k.lower() in builder.lower() for k in cfg[tier]["keywords"]):
            return cfg[tier]["label"], cfg[tier]["points"]
    return cfg["other"]["label"], cfg["other"]["points"]


def mark_suspicious(ts, ratio):
    """앞뒤 1년 같은 평형 중개거래 중위가보다 크게 낮은 거래에 suspicious 표시."""
    def day(t):
        return date.fromisoformat(t["date"]).toordinal()
    market = [t for t in ts if not is_direct(t)]
    for t in market:
        others = [o["price"] for o in market if o is not t and abs(day(o) - day(t)) <= 365]
        t["suspicious"] = len(others) >= 3 and t["price"] < ratio * statistics.median(others)


def is_direct(t):
    return t.get("dealingGbn", "").strip() == "직거래"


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
        sub = [t for t in trades if t["gu"] == gu and f["min_area_m2"] <= t["area"] <= f["max_area_m2"] and not is_direct(t)]
        district[gu] = monthly(sub)

    # 단지 x 평형(전용면적 반올림) 그룹
    groups = defaultdict(list)
    for t in trades:
        cid = t.get("aptSeq") or f"{t['gu']}|{t['umdNm']}|{t['aptNm']}"
        groups[(cid, int(t["area"]))].append(t)  # 59.18/59.99 같은 59타입은 한 평형으로

    complexes = load_json(ROOT / "data" / "complexes.json", {})
    has_info = any(c.get("households") for c in complexes.values())
    cidx = build_complex_index(complexes)
    overrides = load_json(ROOT / "config" / "complex_overrides.json", {})
    overrides = {k: complexes.get(v) for k, v in overrides.items() if not k.startswith("_") and complexes.get(v)}
    builders_cfg = load_json(ROOT / "config" / "builders.json")

    kakao_key = os.environ.get("KAKAO_REST_KEY", "").strip()
    geo_path = ROOT / "data" / "geo_cache.json"
    geo = load_json(geo_path, {})
    geo_errors = defaultdict(int)

    items, excluded = [], defaultdict(int)
    for (cid, area_i), ts in groups.items():
        ts.sort(key=lambda t: t["date"])
        last = ts[-1]
        area = round(statistics.median(t["area"] for t in ts), 2)
        if not (f["min_area_m2"] <= area <= f["max_area_m2"]):
            continue  # 평형 조건 밖은 집계하지 않음
        # 직거래는 가족 간 거래 등 시세와 동떨어진 경우가 많아 가격 판단에서 뺀다(그래프에는 따로 표시)
        mark_suspicious(ts, f["suspicious_ratio"])
        market = [t for t in ts if not is_direct(t) and not t.get("suspicious")]
        recent = [t for t in market if t["date"] >= cutoff]
        if not recent:
            excluded["최근 거래 없음"] += 1
            continue
        price = recent[-1]["price"]
        age = this_year - last["buildYear"] if last["buildYear"] else 99
        if price > f["max_price_manwon"]:
            excluded["16.5억 초과"] += 1
            continue
        if age > f["max_age_years"]:
            excluded["연식 초과"] += 1
            continue

        cx = match_complex(last["gu"], last["umdNm"], last["aptNm"], last["buildYear"], cidx, overrides)
        households = cx.get("households") if cx else None
        builder = cx.get("builder") if cx else None
        if has_info and not cx:
            excluded["단지 정보 없음(대부분 150세대 미만 소규모)"] += 1
            continue
        if households is not None and households < f["min_households"]:
            excluded["400세대 미만"] += 1
            continue  # 연결은 됐지만 세대수를 아직 못 받은 단지는 "?"로 남겨 둔다
        kind = cx.get("kind") if cx else None
        parking = round(cx["parking"] / households, 2) if cx and cx.get("parking") and households else None
        far = cx.get("far") if cx else None
        if kind and any(k in kind for k in f.get("exclude_kinds", [])):
            excluded["주상복합"] += 1
            continue
        if parking is not None and parking < f["min_parking_per_household"]:
            excluded["주차 1.0대/세대 미만"] += 1
            continue
        if far is not None and far > f["max_far_percent"]:
            excluded["용적률 300% 초과"] += 1
            continue
        builder_tier, builder_pts = builder_grade(builder, builders_cfg)

        dong = areas["dongs"].get(last["gu"], {}).get(last["umdNm"], areas["default_dong"])
        base = {"gu": last["gu"], "umdNm": last["umdNm"], "jibun": last["jibun"], "aptNm": last["aptNm"]}
        g = geo.get(cid)
        if g is None and kakao_key:
            try:
                g = geocode(base, kakao_key, rides)
                geo[cid] = g
            except Exception as e:  # noqa: BLE001
                geo_errors[str(e)[:160]] += 1
        source = "추정(동 단위)"
        near = None
        if g and g.get("stations"):
            near = g["stations"][0]
            for st_ in g["stations"]:
                st_["ride"] = rides.get(st_["name"])  # 소요시간 표가 바뀌어도 반영되도록 매번 다시 찾음
            best = min((s for s in g["stations"] if s["ride"] is not None),
                       key=lambda s: s["walk"] + s["ride"], default=None)
            walk, station = near["walk"], near["name"]
            if best:
                commute, commute_via = best["walk"] + best["ride"], best["name"]
            else:  # 근처 역이 소요시간 표에 없으면 동 대표역 추정값 사용
                ride = rides.get(dong["station"]) if dong["station"] else None
                commute = dong["walk"] + ride if ride is not None else None
                commute_via = dong["station"]
            source = "카카오 지도 거리 기반"
        else:
            walk, station = dong["walk"], dong["station"]
            ride = rides.get(station) if station else None
            commute = walk + ride if ride is not None else None
            commute_via = station
        if commute is None:
            commute = 99
        if commute > f["max_commute_min"]:
            excluded[f"출퇴근 {f['max_commute_min']}분 초과"] += 1
            continue

        item = {
            "id": f"{cid}_{area_i}",
            **base,
            "area": area,
            "pyeong": round(area / 3.3058, 1),
            "buildYear": last["buildYear"],
            "age": age,
            "price": price,
            "overTarget": price > f["target_price_manwon"],
            "priceDate": recent[-1]["date"],
            "recentMedian": int(statistics.median(t["price"] for t in recent)),
            "recentCount": len(recent),
            "station": station,
            "walk": walk,
            "commute": commute,
            "commuteVia": commute_via,
            "flat": dong["flat"],
            "households": households,
            "builder": builder,
            "builderTier": builder_tier,
            "builderPoints": builder_pts,
            "kind": kind,
            "parkingPerHousehold": parking,
            "far": far,
            "kaptName": cx.get("name") if cx else None,
            "locSource": source,
            "monthly": monthly(market),
            "trades": [{"d": t["date"], "p": t["price"], "f": t["floor"], "a": t["area"], "direct": is_direct(t), "sus": bool(t.get("suspicious"))} for t in ts[-30:]],
            "suspiciousCount": sum(1 for t in ts if t.get("suspicious")),
        }
        item["scores"], item["total"] = score(item, cfg)
        items.append(item)

    items.sort(key=lambda i: -i["total"])
    for k, v in geo_errors.items():
        print(f"::warning::카카오 위치 조회 실패 {v}건: {k}")
    if kakao_key:
        print(f"카카오 위치 정보 {sum(1 for v in geo.values() if v)}개 단지")
        geo_path.write_text(json.dumps(geo, ensure_ascii=False, indent=1), encoding="utf-8")

    latest_trade = max(t["date"] for t in trades)
    out = {
        "generatedAt": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "latestTradeDate": latest_trade,
        "tradeCount": len(trades),
        "config": cfg,
        "excluded": excluded,
        "complexInfoAvailable": has_info,
        "district": district,
        "items": items,
    }
    (ROOT / "site" / "data.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"후보 {len(items)}개 (거래 {len(trades)}건, 최신 거래일 {latest_trade}), 제외: {dict(excluded)}")


if __name__ == "__main__":
    main()
