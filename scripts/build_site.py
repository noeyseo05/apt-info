#!/usr/bin/env python3
"""수집한 실거래 데이터를 단지·평형 단위로 묶고, 조건 필터와 가산점을 적용해 site/data.json 을 만든다.

- data/geo_osm.json(OpenStreetMap 좌표)에 단지 좌표가 있으면 가까운 지하철역까지 직선거리로
  도보 시간·출퇴근 시간을 단지별로 계산한다. 없으면 config/areas.json 의 동 단위 추정값을 쓴다.
"""
import difflib
import json
import math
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


# ---------- 좌표 기반 역 거리 (OpenStreetMap 좌표, scripts/fetch_geo.py) ----------
def haversine_m(a, b):
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def nearby_stations(pt, stations, rides, n=5):
    rows = []
    for st in stations:
        d = haversine_m(pt, (st["lat"], st["lon"]))
        rows.append({"name": st["name"], "walk": round(d * ROUTE_FACTOR / WALK_M_PER_MIN), "dist": round(d),
                     "ride": rides.get(st["name"])})
    rows.sort(key=lambda r: r["dist"])
    return rows[:n]


# ---------- 점수 ----------
def station_points(walk, light, w):
    pts = band_score(walk, w["bands"])
    return round(pts * w.get("light_rail_factor", 1), 2) if light else pts


def band_score(value, bands):
    for limit, pts in bands:
        if value <= limit:
            return pts
    return 0


def size_score(area, w):
    for (lo, hi), pts in w["bands"]:
        if lo <= area <= hi:
            return pts
    if area < 59:  # 원래 범위보다 작으면 59타입 점수에서 1㎡당 감점
        return round(max(0, 7 - (59 - area) * w["below_per_m2"]), 1)
    return round(max(0, 10 - (area - 85) * w["above_per_m2"]), 1)  # 85㎡ 초과


def score(item, cfg):
    w = cfg["weights"]
    s = {
        "station": station_points(item["walk"], item.get("stationLight"), w["station"]),
        "flat": round(item["flat"] * w["flat"]["max"], 1),
        "size": size_score(item["area"], w["size"]),
        "price": price_score(item["price"], {**w["price"], "target": cfg["filters"]["target_price_manwon"], "cap": cfg["filters"]["max_price_manwon"]}),
        "commute": band_score(item["commute"], w["commute"]["bands"]),
        "age": w["age"]["old_points"] if item["buildYear"] and item["buildYear"] <= w["age"]["old_until_year"] else band_score(item["age"], w["age"]["bands"]),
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


def addr_jibun(addr, dong):
    """'서울특별시 강서구 염창동 277-24 e편한세상 염창' -> ('277', '24')"""
    tail = addr.split(dong, 1)[1] if dong and addr and dong in addr else ""
    m = re.match(r"\s*(산\s*)?(\d+)(?:-(\d+))?", tail)
    return (m.group(2), m.group(3) or "0") if m else None


def match_complex(gu, dong, apt_name, build_year, idx, overrides, jibun=None):
    key = f"{gu}|{dong}|{apt_name}"
    if key in overrides:
        return overrides[key]
    if apt_name in overrides:
        return overrides[apt_name]
    n, k = norm(apt_name), core(apt_name, dong)
    tj = None
    if jibun:
        m = re.match(r"(\d+)(?:-(\d+))?", str(jibun))
        tj = (m.group(1), m.group(2) or "0") if m else None
    pool = [c for c in idx.get((gu, dong), []) if c.get("name")]
    # 0) 같은 지번에 있는 단지 정보가 있으면 그것을 쓴다 (실거래는 분양 세대라 임대 단지는 뺀다)
    if tj:
        same = [c for c in pool if addr_jibun(c.get("addr"), dong) == tj and "임대" not in c["name"]]
        if not same:
            same = [c for c in pool if (aj := addr_jibun(c.get("addr"), dong)) and aj[0] == tj[0] and "임대" not in c["name"]]
        if len(same) == 1:
            y = (same[0].get("useDate") or "")[:4]
            if not (y.isdigit() and build_year and abs(int(y) - build_year) > 3):
                return same[0]
    best, best_score = None, 0.0
    # 1) 같은 동 안에서 이름 유사도로 찾기
    for c in pool:
        cn, ck = norm(c.get("name")), core(c.get("name"), dong)
        if not cn:
            continue
        aj = addr_jibun(c.get("addr"), dong)
        y0 = (c.get("useDate") or "")[:4]
        # 지번도 준공 연도도 다르면 이름만 비슷한 다른 단지로 본다
        if tj and aj and aj[0] != tj[0] and y0.isdigit() and build_year and abs(int(y0) - build_year) > 1:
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
        if "임대" in c["name"]:
            sc -= 0.3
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


def build_watch(all_trades, areas, cfg, cidx, overrides):
    """눈여겨 볼 부동산: 1년 전(9~15개월 전) 대비 최근 3개월 중개거래 중위가가 5% 이상 내린 단지·평형.
    가격 상한은 없고 평수·주차·연식·세대수 조건만 적용한다."""
    f, wcfg = cfg["filters"], cfg.get("watch", {})
    gus = set(areas.get("watch_gus", []))
    today_d = date.fromisoformat(os.environ["AS_OF"]) if os.environ.get("AS_OF") else date.today()
    iso = lambda days: (today_d - timedelta(days=days)).isoformat()
    recent_from = iso(wcfg.get("recent_days", 91))
    base_from, base_to = iso(wcfg.get("base_from_days", 455)), iso(wcfg.get("base_to_days", 275))
    min_n, min_drop = wcfg.get("min_trades", 2), wcfg.get("min_drop_pct", 5)
    groups = defaultdict(list)
    for t in all_trades:
        if t["gu"] in gus:
            groups[(t.get("aptSeq") or f"{t['gu']}|{t['umdNm']}|{t['aptNm']}", int(t["area"]))].append(t)
    out = []
    for (cid, area_i), ts in groups.items():
        ts.sort(key=lambda t: t["date"])
        last = ts[-1]
        area = round(statistics.median(t["area"] for t in ts), 2)
        if area < f["min_area_m2"] or (f["max_area_m2"] and area > f["max_area_m2"]):
            continue
        mark_suspicious(ts, f["suspicious_ratio"])
        market = [t for t in ts if not is_direct(t) and not t.get("suspicious")]
        rec_t = [t for t in market if t["date"] >= recent_from]
        base_t = [t for t in market if base_from <= t["date"] <= base_to]
        rec, base = [t["price"] for t in rec_t], [t["price"] for t in base_t]
        if len(rec) < min_n or len(base) < min_n:
            continue
        rm, bm = statistics.median(rec), statistics.median(base)
        change = round((rm / bm - 1) * 100, 1)
        if change > -min_drop:
            continue
        age = this_year_of(today_d) - last["buildYear"] if last["buildYear"] else 99
        if not last["buildYear"] or last["buildYear"] < f["min_build_year"]:
            continue
        cx = match_complex(last["gu"], last["umdNm"], last["aptNm"], last["buildYear"], cidx, overrides, last.get("jibun"))
        households = cx.get("households") if cx else None
        if households is not None and households < f["min_households"]:
            continue
        parking = round(cx["parking"] / households, 2) if cx and cx.get("parking") and households else None
        if parking is not None and parking < f["min_parking_per_household"]:
            continue
        recent12 = [t for t in market if t["date"] >= iso(30 * f["recent_months_for_price"])]
        out.append({
            "id": f"w{cid}_{area_i}", "gu": last["gu"], "umdNm": last["umdNm"], "jibun": last["jibun"], "aptNm": last["aptNm"],
            "area": area, "pyeong": round(area / 3.3058, 1), "buildYear": last["buildYear"], "age": age,
            "households": households, "parkingPerHousehold": parking, "builder": cx.get("builder") if cx else None,
            "basePrice": int(bm), "baseN": len(base), "baseDates": [base_t[0]["date"], base_t[-1]["date"]] if base_t else None,
            "recentDates": [rec_t[0]["date"], rec_t[-1]["date"]] if rec_t else None, "recentPrice": int(rm), "recentN": len(rec), "change": change,
            "price": market[-1]["price"], "priceDate": market[-1]["date"],
            "recentCount": len(recent12), "recentMedian": int(statistics.median(t["price"] for t in recent12)) if recent12 else None,
            "locSource": "-", "monthly": monthly(market),
            "trades": [{"d": t["date"], "p": t["price"], "f": t["floor"], "a": t["area"], "direct": is_direct(t), "sus": bool(t.get("suspicious"))} for t in ts[-30:]],
            "suspiciousCount": sum(1 for t in ts if t.get("suspicious")),
        })
    out.sort(key=lambda w: w["change"])
    return out


def this_year_of(d):
    return d.year


def _ym_shift(ym, k):
    y, m = int(ym[:4]), int(ym[5:7]) + k
    while m <= 0:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return f"{y}-{m:02d}"


def same_unit_change(cur, prev, min_pairs=5):
    """같은 단지·같은 평형끼리 두 기간 중위가 비율의 중간값(%). 단지 구성 차이로 생기는 착시를 줄인다."""
    def by_unit(ts):
        d = defaultdict(list)
        for t in ts:
            d[(t.get("aptSeq") or f"{t['gu']}|{t['umdNm']}|{t['aptNm']}", int(t["area"]))].append(t["price"])
        return d
    a, b = by_unit(cur), by_unit(prev)
    ratios = [statistics.median(a[k]) / statistics.median(b[k]) for k in a.keys() & b.keys()]
    if len(ratios) < min_pairs:
        return None, len(ratios)
    return round((statistics.median(ratios) - 1) * 100, 1), len(ratios)


def build_trend(seoul_trades, today_d, f):
    """서울 시세 동향: 구별 월별 평당 중위가·거래량, 최근 3개월 지표, 같은 단지·평형 비교 변동률, R-ONE 공식 지수."""
    market = [t for t in seoul_trades if not is_direct(t)]
    cur_m = today_d.strftime("%Y-%m")             # 이번 달: 신고 기간이 남아 집계 중
    win = [_ym_shift(cur_m, -k) for k in (3, 2, 1)]  # 직전 완결 3개월
    prev_win = [_ym_shift(m, -12) for m in win]
    last, before = win[-1], win[-2]
    first_m = _ym_shift(cur_m, -35)
    ppy = lambda t: t["price"] / (t["area"] / 3.3058)

    PERIODS = (12, 9, 6, 3, 1)
    SIZES = {"all": (0, 999), "20": (50, 75), "30": (75, 99), "40": (99, 999)}  # 공급 20평대≈전용 50~75㎡, 30평대≈75~99㎡

    def summary(ts):
        by = defaultdict(list)
        for t in ts:
            if t["date"][:7] >= first_m:
                by[t["date"][:7]].append(t)
        monthly = [{"m": m, "ppy": int(statistics.median(ppy(t) for t in v)), "n": len(v)} for m, v in sorted(by.items())]
        cur = [t for m in win for t in by.get(m, [])]
        prev = [t for m in prev_win for t in by.get(m, [])]
        yoy, pairs = same_unit_change(cur, prev)
        mom, mpairs = same_unit_change(by.get(last, []), by.get(before, []))
        t59 = [t["price"] for t in cur if 59 <= t["area"] < 61]
        t84 = [t["price"] for t in cur if 84 <= t["area"] < 86]
        # 기간 × 평형별: 같은 단지·평형 비교 변동률과 최근 구간 지표
        size = {}
        for sk, (lo, hi) in SIZES.items():
            fit = lambda L: [t for t in L if lo <= t["area"] < hi]
            c3 = fit(cur)
            row = {"ppy": int(statistics.median(ppy(t) for t in c3)) if c3 else None,
                   "price": int(statistics.median(t["price"] for t in c3)) if c3 else None,
                   "under": round(sum(1 for t in c3 if t["price"] <= f["max_price_manwon"]) / len(c3) * 100) if c3 else None,
                   "n3": len(c3), "chg": {}}
            for p in PERIODS:
                ms_now = [last] if p == 1 else win
                ms_then = [_ym_shift(m, -p) for m in ms_now]
                a = fit([t for m in ms_now for t in by.get(m, [])])
                b = fit([t for m in ms_then for t in by.get(m, [])])
                row["chg"][str(p)] = list(same_unit_change(a, b))
            size[sk] = row
        return {
            "monthly": monthly,
            "ppy": int(statistics.median(ppy(t) for t in cur)) if cur else None,
            "p59": int(statistics.median(t59)) if t59 else None,
            "p84": int(statistics.median(t84)) if t84 else None,
            "under": round(sum(1 for t in cur if t["price"] <= f["max_price_manwon"]) / len(cur) * 100) if cur else None,
            "n3": len(cur), "yoy": yoy, "yoyPairs": pairs, "mom": mom, "momPairs": mpairs,
            "months": len({m for m in by if m < cur_m}), "size": size,
        }

    by_gu = defaultdict(list)
    for t in market:
        by_gu[t["gu"]].append(t)
    out = {"window": [win[0], win[-1]], "last": last, "prevWindow": [prev_win[0], prev_win[-1]], "current": cur_m,
           "seoul": summary(market), "gus": {g: summary(v) for g, v in by_gu.items()}}
    rone = load_json(ROOT / "data" / "rone_index.json", {})
    if rone.get("series"):
        def chg(s, a, b):
            d = {x["m"]: x["v"] for x in s}
            return round((d[a] / d[b] - 1) * 100, 2) if a in d and b in d else None
        out["rone"] = {"fetched": rone.get("fetched"), "table": rone.get("table"), "series": {}}
        for name, s in rone["series"].items():
            s = [x for x in s if x["m"] >= first_m]
            if not s:
                continue
            lm = s[-1]["m"]
            out["rone"]["series"][name] = {"data": s, "last": lm, "mom": chg(s, lm, _ym_shift(lm, -1)), "yoy": chg(s, lm, _ym_shift(lm, -12)),
                                           "chg": {str(p): chg(s, lm, _ym_shift(lm, -p)) for p in (12, 9, 6, 3, 1)}}
    wk = weekly_summary(load_json(ROOT / "data" / "rone_weekly.json", {}).get("data", {}))
    if wk:
        out["weekly"] = wk
    return out


def weekly_summary(data):
    """한국부동산원 주간 지수(구별, 있으면 서울 전체): 가장 최근 주의 전주 대비 변동률과 연속 하락·상승 주 수."""
    def run(h):
        ks = sorted(h)
        if len(ks) < 2:
            return None
        ch = [round((h[ks[i]][1] / h[ks[i - 1]][1] - 1) * 100, 2) for i in range(1, len(ks))]
        streak, sign = 0, (ch[-1] > 0) - (ch[-1] < 0)
        for c in reversed(ch):
            if sign and ((c > 0) - (c < 0)) == sign:
                streak += 1
            else:
                break
        return {"week": ks[-1], "date": h[ks[-1]][2] if len(h[ks[-1]]) > 2 else None, "chg": ch[-1], "streak": streak * sign,
                "recent": ch[-4:]}
    gus = {g: r for g, h in data.items() if g != "서울" and (r := run(h))}
    if not gus:
        return None
    latest = max(r["week"] for r in gus.values())
    gus = {g: r for g, r in gus.items() if r["week"] == latest}
    seoul = run(data["서울"]) if "서울" in data else None
    if seoul and seoul["week"] != latest:
        seoul = None
    date = next((r["date"] for r in [seoul, *gus.values()] if r and r["date"]), None)
    return {"week": latest, "date": date, "seoul": seoul, "gus": {g: {"chg": r["chg"], "streak": r["streak"]} for g, r in gus.items()}}


DROP_STATE = ROOT / "data" / "candidate_state.json"
DROP_KEEP_DAYS = 90


NEWS_STATE = ROOT / "data" / "news.json"
NEWS_KEEP_DAYS = 60


def track_news(items, prev_cands, drops):
    """새 소식: 새로 후보가 된 단지, 후보 단지의 새 중개거래, 후보에서 빠진 단지, 기능 변경(config/changelog.json).
    새 후보·새 거래는 data/news.json 에 쌓아 두고(60일), 빠진 단지는 최근에 제외된 곳 기록에서 가져온다."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    cutoff = (datetime.now(KST) - timedelta(days=NEWS_KEEP_DAYS)).strftime("%Y-%m-%d")
    first_run = not NEWS_STATE.exists()
    news = [n for n in load_json(NEWS_STATE, []) if n["date"] >= cutoff]
    seen = {(n["kind"], n.get("id"), n.get("tradeDate")) for n in news}
    label = lambda i: f'{i["aptNm"]} {i["pyeong"]:.0f}평 · {i["gu"]} {i["umdNm"]}'  # noqa: E731
    for i in items:
        p = (prev_cands or {}).get(i["id"])
        if prev_cands is not None and p is None and ("new", i["id"], None) not in seen:
            news.append({"date": today, "kind": "new", "id": i["id"], "text": f'{label(i)} 후보로 들어옴 ({i["total"]}점, {won(i["price"])})'})
        ts = [t for t in i["trades"] if not t.get("direct")]
        last = ts[-1] if ts else None
        if first_run:  # 처음 만들 때는 최근 30일 계약 거래로 채운다 (날짜 = 계약일)
            for k, t in enumerate(ts):
                if t["d"] >= (datetime.now(KST) - timedelta(days=30)).strftime("%Y-%m-%d") and k:
                    news.append(_trade_news(i, t, ts[k - 1]["p"], t["d"], label))
            continue
        if p and last and p.get("lastDate") and last["d"] > p["lastDate"] and ("trade", i["id"], last["d"]) not in seen:
            news.append(_trade_news(i, last, p.get("lastPrice"), today, label))
    NEWS_STATE.write_text(json.dumps(news, ensure_ascii=False, indent=1), encoding="utf-8")
    out = list(news)
    for d in drops:
        if d["date"] >= cutoff:
            out.append({"date": d["date"], "kind": "drop", "id": d["id"], "text": f'{d["aptNm"]} {d["pyeong"]:.0f}평 · {d["gu"]} {d["umdNm"]} 후보에서 빠짐: {d["reason"]}'})
    for e in load_json(ROOT / "config" / "changelog.json", {}).get("entries", []):
        if e["date"] >= cutoff:
            out.append({"date": e["date"], "kind": "feature", "text": e["text"]})
    order = {"new": 0, "drop": 1, "trade": 2, "feature": 3}
    out.sort(key=lambda n: (n["date"], -order[n["kind"]]), reverse=True)
    return out[:80]


def _trade_news(i, t, before, day, label):
    diff = f' (직전 {won(before)}, {(t["p"] / before - 1) * 100:+.1f}%)' if before else ""
    return {"date": day, "kind": "trade", "id": i["id"], "tradeDate": t["d"],
            "text": f'{label(i)} 새 거래 {won(t["p"])} · {t["d"][5:].replace("-", ".")} 계약{diff}'}


def won(m):
    if m is None:
        return "-"
    eok, rest = divmod(int(m), 10000)
    return (f"{eok}억" if eok else "") + (f" {rest:,}" if rest else "")


def track_drops(items, why, last_trade):
    """어제까지 후보였다가 오늘 빠진 단지를 사유와 함께 기록(최근 90일 보관). 다시 후보가 되면 목록에서 지운다."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    state = load_json(DROP_STATE, {})
    prev = state.get("candidates")
    cur = {}
    for i in items:
        cur[i["id"]] = {k: i[k] for k in ("aptNm", "gu", "umdNm", "area", "pyeong")}
        ts = [t for t in i["trades"] if not t.get("direct")]
        if ts:
            cur[i["id"]].update(lastDate=ts[-1]["d"], lastPrice=ts[-1]["p"])
    drops = [d for d in state.get("drops", []) if d["id"] not in cur]
    if prev is not None:
        known = {d["id"] for d in drops}
        for gid, info in prev.items():
            if gid not in cur and gid not in known:
                info = {k: v for k, v in info.items() if k not in ("lastDate", "lastPrice")}
                drops.append({"id": gid, **info, "date": today, "reason": why.get(gid, "평형 범위 밖 또는 거래 자료에서 빠짐")})
    cutoff = (datetime.now(KST) - timedelta(days=DROP_KEEP_DAYS)).strftime("%Y-%m-%d")
    for d in drops:  # 마지막 중개거래가는 매일 최신값으로 갱신
        d.update(last_trade.get(d["id"], {}))
    drops = sorted((d for d in drops if d["date"] >= cutoff), key=lambda d: (d["date"], d["aptNm"]), reverse=True)
    DROP_STATE.write_text(json.dumps({"candidates": cur, "drops": drops}, ensure_ascii=False, indent=1), encoding="utf-8")
    return drops, prev


def main():
    cfg = load_json(ROOT / "config" / "scoring.json")
    areas = load_json(ROOT / "config" / "areas.json")
    f = cfg["filters"]
    rides = {k: v for k, v in areas["station_to_yangjae_min"].items() if not k.startswith("_")}
    lawd_to_gu = areas["districts"]
    light_rail = set(cfg["weights"]["station"].get("light_rail_stations", []))
    watch_districts = {k: v for k, v in areas.get("watch_districts", {}).items() if not k.startswith("_")}
    trend_districts = {k: v for k, v in areas.get("trend_districts", {}).items() if not k.startswith("_")}
    all_gu = {**lawd_to_gu, **watch_districts, **trend_districts}
    dong_filter = {k: v for k, v in areas.get("dong_filter", {}).items() if not k.startswith("_")}
    # AS_OF=YYYY-MM-DD 로 실행하면 그날까지의 거래만으로 계산(과거 후보 목록 재현용, 결과 파일은 쓰지 않음)
    as_of = os.environ.get("AS_OF")
    today_d = date.fromisoformat(as_of) if as_of else date.today()
    this_year = today_d.year
    cutoff = (today_d - timedelta(days=30 * f["recent_months_for_price"])).isoformat()

    trades = []
    for p in sorted((ROOT / "data" / "trades").glob("*.json")):
        gu = all_gu.get(p.stem.split("_")[0])
        if gu is None:
            continue
        for t in load_json(p, []):
            if t.get("cancelled") or not t.get("price"):
                continue
            if as_of and t["date"] > as_of:
                continue
            t["gu"] = gu
            trades.append(t)
    if not trades:
        sys.exit("data/trades 에 데이터가 없습니다. fetch_trades.py 를 먼저 실행하세요.")
    seoul_trades = trades  # 서울 시세 동향: 구 전체
    main_gus = set(lawd_to_gu.values())
    # 후보·눈여겨 볼 부동산: 일부 동만 보는 구(예: 강서구 마곡동)는 그 동만
    all_trades = [t for t in seoul_trades if not (t["gu"] in dong_filter and t.get("umdNm") not in dong_filter[t["gu"]])]
    trades = [t for t in all_trades if t["gu"] in main_gus]

    # 구별 추세(59~85㎡)
    district = {}
    for gu in lawd_to_gu.values():
        sub = [t for t in trades if t["gu"] == gu and cfg["trend_area_m2"][0] <= t["area"] <= cfg["trend_area_m2"][1] and not is_direct(t)]
        district[gu] = monthly(sub)

    # 단지 x 평형(전용면적 반올림) 그룹
    groups = defaultdict(list)
    for t in trades:
        cid = t.get("aptSeq") or f"{t['gu']}|{t['umdNm']}|{t['aptNm']}"
        groups[(cid, int(t["area"]))].append(t)  # 59.18/59.99 같은 59타입은 한 평형으로

    complexes = load_json(ROOT / "data" / "complexes.json", {})
    # K-apt 세대수(kaptdaCnt)가 부풀려진 단지가 많다(임대분 중복 등). K-apt 호수(hoCnt)와
    # 건축물대장 세대수가 서로 10% 안으로 맞는데 kaptdaCnt만 10% 넘게 어긋나면 호수를 쓴다.
    n_cross = 0
    for c in complexes.values():
        h, ho, bh = c.get("households"), c.get("hoCnt"), (c.get("bld") or {}).get("hhld")
        if h and ho and bh and abs(ho - bh) <= 0.1 * ho and abs(h - ho) > 0.1 * ho:
            c["households"] = ho; c["householdsSrc"] = "hoCnt+건축물대장"; n_cross += 1
    if n_cross:
        print(f"세대수 교차검증으로 바로잡은 단지 {n_cross}곳", file=sys.stderr)
    # K-apt 값이 틀린 단지는 config/complex_fixes.json 으로 바로잡는다
    for code, fix in load_json(ROOT / "config" / "complex_fixes.json", {}).items():
        if not code.startswith("_") and code in complexes:
            complexes[code] = {**complexes[code], **{k: v for k, v in fix.items() if not k.startswith("_") and k != "name"}}
    has_info = any(c.get("households") for c in complexes.values())
    cidx = build_complex_index(complexes)
    overrides = load_json(ROOT / "config" / "complex_overrides.json", {})
    overrides = {k: (None if v == "NONE" else complexes.get(v)) for k, v in overrides.items()
                 if not k.startswith("_") and (v == "NONE" or complexes.get(v))}
    builders_cfg = load_json(ROOT / "config" / "builders.json")

    geo = load_json(ROOT / "data" / "geo_osm.json", {})
    geo_cx, geo_st = geo.get("complexes", {}), geo.get("stations", [])
    st_by_name = {st["name"]: st for st in geo_st}

    items, excluded, why, last_trade = [], defaultdict(int), {}, {}
    verify_targets = set()
    for (cid, area_i), ts in groups.items():
        gid = f"{cid}_{area_i}"
        ts.sort(key=lambda t: t["date"])
        last = ts[-1]
        area = round(statistics.median(t["area"] for t in ts), 2)
        if area < f["min_area_m2"] or (f["max_area_m2"] and area > f["max_area_m2"]):
            why[gid] = f"전용 {f['min_area_m2']}㎡ 미만 ({area}㎡)" if area < f["min_area_m2"] else f"전용 {f['max_area_m2']}㎡ 초과 ({area}㎡)"
            continue  # 평형 조건 밖은 집계하지 않음
        # 직거래는 가족 간 거래 등 시세와 동떨어진 경우가 많아 가격 판단에서 뺀다(그래프에는 따로 표시)
        mark_suspicious(ts, f["suspicious_ratio"])
        market = [t for t in ts if not is_direct(t) and not t.get("suspicious")]
        recent = [t for t in market if t["date"] >= cutoff]
        if market:
            last_trade[gid] = {"lastPrice": market[-1]["price"], "lastDate": market[-1]["date"]}
        if not recent:
            excluded["최근 거래 없음"] += 1; why[gid] = f"최근 {f['recent_months_for_price']}개월 중개거래 없음"
            continue
        price = recent[-1]["price"]
        age = this_year - last["buildYear"] if last["buildYear"] else 99
        if price > f["max_price_manwon"]:
            excluded["16.5억 초과"] += 1; why[gid] = f"가격 16.5억 초과 ({price / 10000:.2f}억)"
            continue
        if not last["buildYear"] or last["buildYear"] < f["min_build_year"]:
            excluded["연식(2000년 이전 준공)"] += 1
            why[gid] = f"{f['min_build_year']}년 이전 준공 ({last['buildYear']}년)" if last["buildYear"] else "준공 연도 정보 없음"
            continue

        cx = match_complex(last["gu"], last["umdNm"], last["aptNm"], last["buildYear"], cidx, overrides, last.get("jibun"))
        if cx and cx.get("kaptCode"):
            verify_targets.add(cx["kaptCode"])  # 단지 정보로 후보 여부가 갈리는 단지: 세대수 교차검증 대상
        if cx and "kind" not in cx:  # 단지 목록에만 있고 세부 정보(세대수 등)를 아직 못 받은 단지는 받을 때까지 보류
            excluded["단지 정보 수집 중"] += 1; why[gid] = "단지 정보 수집 중"
            continue
        households = (cx.get("households") or None) if cx else None
        builder = cx.get("builder") if cx else None
        if has_info and not cx:
            excluded["단지 정보 없음(대부분 150세대 미만 소규모)"] += 1; why[gid] = "단지 정보 없음"
            continue
        if households is not None and households < f["min_households"]:
            excluded["400세대 미만"] += 1; why[gid] = f"400세대 미만 ({households}세대)"
            continue  # 연결은 됐지만 세대수를 아직 못 받은 단지는 "?"로 남겨 둔다
        kind = cx.get("kind") if cx else None
        parking = round(cx["parking"] / households, 2) if cx and cx.get("parking") and households else None
        far = cx.get("far") if cx else None
        if kind and any(k in kind for k in f.get("exclude_kinds", [])):
            excluded["주상복합"] += 1; why[gid] = "주상복합"
            continue
        if parking is not None and parking < f["min_parking_per_household"]:
            excluded["주차 1.0대/세대 미만"] += 1; why[gid] = f"주차 1.0대/세대 미만 ({parking}대)"
            continue
        if far is not None and far > f["max_far_percent"]:
            excluded["용적률 300% 초과"] += 1; why[gid] = f"용적률 300% 초과 ({far}%)"
            continue
        builder_tier, builder_pts = builder_grade(builder, builders_cfg)

        dong = areas["dongs"].get(last["gu"], {}).get(last["umdNm"], areas["default_dong"])
        base = {"gu": last["gu"], "umdNm": last["umdNm"], "jibun": last["jibun"], "aptNm": last["aptNm"]}
        source = "추정(동 단위)"
        pt = geo_cx.get(cx["kaptCode"]) if cx else None
        # 이름만 같은 다른 동 단지에 잘못 연결됐는지 점검: 동 대표역에서 3km 넘게 떨어지면 버린다
        rep = st_by_name.get(dong["station"]) if dong["station"] else None
        if pt and rep and haversine_m((pt["lat"], pt["lon"]), (rep["lat"], rep["lon"])) > 3000:
            pt = None
        near_list = nearby_stations((pt["lat"], pt["lon"]), geo_st, rides) if pt and geo_st else []
        if near_list and near_list[0]["walk"] > 30:  # 역에서 너무 멀면 좌표 연결이 틀렸을 가능성
            near_list = []
        if near_list:
            # 경전철 역은 점수를 낮게 주므로, 근처 역 중 점수가 가장 높은 역(같으면 가까운 역)을 쓴다
            near = max(near_list, key=lambda st: (station_points(st["walk"], st["name"] in light_rail, cfg["weights"]["station"]), -st["dist"]))
            best = min((s for s in near_list if s["ride"] is not None),
                       key=lambda s: s["walk"] + s["ride"], default=None)
            walk, station = near["walk"], near["name"]
            if best:
                commute, commute_via = best["walk"] + best["ride"], best["name"]
            else:  # 근처 역이 소요시간 표에 없으면 동 대표역 추정값 사용
                ride = rides.get(dong["station"]) if dong["station"] else None
                commute = dong["walk"] + ride if ride is not None else None
                commute_via = dong["station"]
            source = f"지도 좌표 기반 ({'가장 가까운 역' if near is near_list[0] else '점수 기준 역'} {near['name']} 직선 {near['dist']}m"
            if near is not near_list[0]:
                source += f", 더 가까운 경전철 {near_list[0]['name']} {near_list[0]['walk']}분"
            source += ")"
        else:
            walk, station = dong["walk"], dong["station"]
            ride = rides.get(station) if station else None
            commute = walk + ride if ride is not None else None
            commute_via = station
        if commute is None:
            commute = 99
        if commute > f["max_commute_min"]:
            excluded[f"출퇴근 {f['max_commute_min']}분 초과"] += 1; why[gid] = f"양재 출퇴근 {f['max_commute_min']}분 초과 ({commute}분)" if commute < 99 else "양재 출퇴근 시간 확인 불가"
            continue

        item = {
            "id": gid,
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
            "stationLight": station in light_rail,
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
    watch = build_watch(all_trades, areas, cfg, cidx, overrides)
    trend = build_trend(seoul_trades, today_d, f)
    if as_of:
        json.dump({"items": [{k: i[k] for k in ("id", "aptNm", "gu", "umdNm", "area", "pyeong")} for i in items], "why": why},
                  sys.stdout, ensure_ascii=False)
        return
    (ROOT / "data" / "verify_targets.json").write_text(json.dumps(sorted(verify_targets)), encoding="utf-8")
    recent_drops, prev_cands = track_drops(items, why, last_trade)
    news = track_news(items, prev_cands, recent_drops)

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
        "recentDrops": recent_drops,
        "watch": watch,
        "trend": trend,
        "news": news,
    }
    (ROOT / "site" / "data.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"후보 {len(items)}개 (거래 {len(trades)}건, 최신 거래일 {latest_trade}), 제외: {dict(excluded)}")


if __name__ == "__main__":
    main()
