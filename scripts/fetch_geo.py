#!/usr/bin/env python3
"""단지·지하철역 좌표를 OpenStreetMap(Overpass API, 키 필요 없음)에서 받아 단지별 가까운 역을 계산한다.

- 지하철역: 서울 일대 railway=station 노드
- 아파트: 구별 경계 안의 이름 있는 주거단지(landuse=residential) / 아파트 건물
- data/complexes.json 의 K-apt 단지와 이름으로 연결해 좌표를 붙인다.
결과: data/geo_osm.json  (OSM 원자료는 30일마다 새로 받음)
"""
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_site import core, norm  # noqa: E402  이름 정규화는 실거래 매칭과 같은 규칙을 쓴다

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "geo_osm.json"
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
UA = "apt-info-dashboard/1.0 (GitHub Actions)"
REFRESH_DAYS = 30


def overpass(query):
    last = None
    for ep in ENDPOINTS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(ep, data=urllib.parse.urlencode({"data": query}).encode(),
                                             headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=180) as r:
                    body = r.read()
                try:
                    return json.loads(body)["elements"]
                except ValueError:
                    raise RuntimeError(f"JSON 아님: {body[:300]!r}") from None
            except urllib.error.HTTPError as e:
                last = RuntimeError(f"{ep} HTTP {e.code}: {e.read()[:300]!r}")
                print(f"  {last}", flush=True)
                time.sleep(10 * (attempt + 1))
            except Exception as e:  # noqa: BLE001
                last = RuntimeError(f"{ep}: {e}")
                print(f"  {last}", flush=True)
                time.sleep(10 * (attempt + 1))
    raise RuntimeError(last)


def center(el):
    if "lat" in el:
        return el["lat"], el["lon"]
    c = el.get("center")
    return (c["lat"], c["lon"]) if c else (None, None)


def fetch_stations():
    q = """[out:json][timeout:120];
    ( node["railway"="station"](37.40,126.75,37.72,127.20);
      node["public_transport"="station"]["subway"="yes"](37.40,126.75,37.72,127.20); );
    out body;"""
    seen = {}
    for el in overpass(q):
        name = el.get("tags", {}).get("name:ko") or el.get("tags", {}).get("name", "")
        name = re.sub(r"\s*\(.*?\)|역$", "", name.strip())
        if name and name not in seen:
            seen[name] = {"name": name, "lat": el["lat"], "lon": el["lon"]}
    return list(seen.values())


def fetch_apartments(gu):
    q = f"""[out:json][timeout:150];
    area["name"="{gu}"]["boundary"="administrative"]->.a;
    ( nwr["landuse"="residential"]["name"](area.a);
      nwr["building"="apartments"]["name"](area.a); );
    out center;"""
    rows = []
    for el in overpass(q):
        name = el.get("tags", {}).get("name:ko") or el.get("tags", {}).get("name", "")
        name = re.sub(r"\s*\d+동$", "", name.strip())  # '래미안 101동' -> '래미안'
        lat, lon = center(el)
        if name and lat and not re.fullmatch(r"\d+동?", name):
            rows.append({"name": name, "lat": lat, "lon": lon})
    return rows


def haversine_m(a, b):
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def match(c, osm_rows):
    """K-apt 단지 이름과 같은 OSM 이름을 찾는다. 같은 이름이 여러 개면 좌표 평균."""
    import difflib
    n, k = norm(c["name"]), core(c["name"], c.get("dong"))
    gu_stem = c["gu"].replace("구", "")
    hits, best = [], 0.0
    for o in osm_rows:
        on, ok = norm(o["name"]), core(o["name"], c.get("dong"))
        if on == n or on.replace(gu_stem, "") == n.replace(gu_stem, ""):
            sc = 1.0
        elif len(k) >= 4 and ok == k:  # '래미안'처럼 짧고 흔한 이름은 핵심어 일치만으로 인정하지 않음
            sc = 0.9
        elif len(n) >= 5 and (n in on or on in n) and abs(len(n) - len(on)) <= 3:
            sc = 0.88
        else:
            sc = difflib.SequenceMatcher(None, n, on).ratio()
        if sc > best + 1e-9:
            hits, best = [o], sc
        elif abs(sc - best) < 1e-9:
            hits.append(o)
    if best < 0.85 or not hits:
        return None
    lat = sum(h["lat"] for h in hits) / len(hits)
    lon = sum(h["lon"] for h in hits) / len(hits)
    # 같은 이름이 구 안에서 멀리 떨어져 여러 곳이면(동명이 단지) 믿지 않는다
    if max(haversine_m((lat, lon), (h["lat"], h["lon"])) for h in hits) > 600:
        return None
    return {"lat": round(lat, 6), "lon": round(lon, 6), "osmName": hits[0]["name"], "score": round(best, 2)}


def main():
    areas = json.loads((ROOT / "config" / "areas.json").read_text(encoding="utf-8"))
    complexes = json.loads((ROOT / "data" / "complexes.json").read_text(encoding="utf-8"))
    geo = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    stale = (date.today() - timedelta(days=REFRESH_DAYS)).isoformat()

    if "--rematch" in sys.argv:
        pass
    elif geo.get("fetched", "") < stale or not geo.get("stations"):
        geo["stations"] = fetch_stations()
        geo["apartments"] = {}
        for gu in areas["districts"].values():
            geo["apartments"][gu] = fetch_apartments(gu)
            time.sleep(5)
        geo["fetched"] = date.today().isoformat()
    for gu in areas["districts"].values():  # 새로 추가된 구
        if gu not in geo.get("apartments", {}) and "--rematch" not in sys.argv:
            geo.setdefault("apartments", {})[gu] = fetch_apartments(gu)
    print(f"역 {len(geo['stations'])}개, 아파트 이름 " +
          ", ".join(f"{g} {len(v)}개" for g, v in geo["apartments"].items()))

    geo["complexes"] = {}
    for code, c in complexes.items():
        m = match(c, geo["apartments"].get(c.get("gu"), []))
        if m:
            geo["complexes"][code] = m
    print(f"좌표를 찾은 단지 {len(geo['complexes'])}/{len(complexes)}개")
    OUT.write_text(json.dumps(geo, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
