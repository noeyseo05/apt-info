#!/usr/bin/env python3
"""공동주택 단지 정보(세대수, 시공사, 사용승인일)를 K-apt 공공데이터 API로 수집한다.

- 단지 목록: 국토교통부_공동주택 단지 목록제공 서비스 (시군구별)
- 기본 정보: 국토교통부_공동주택 기본 정보제공 서비스 (단지코드별)
두 API 모두 공공데이터포털에서 '활용신청'이 되어 있어야 하며, 인증키는 MOLIT_API_KEY 를 같이 쓴다.
결과: data/complexes.json  {kaptCode: {...}}  (기본 정보는 단지가 처음 목록에 등록될 때 한 번만 수집)
API가 아직 승인 전이면 경고만 남기고 넘어간다(사이트 빌드는 계속됨).
"""
import json
import re
from collections import defaultdict
import os
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "complexes.json"
LIST_EPS = [
    ("https://apis.data.go.kr/1613000/AptListService4/getSigunguAptList4"),
    ("https://apis.data.go.kr/1613000/AptListService3/getSigunguAptList3"),
    ("https://apis.data.go.kr/1613000/AptListService2/getSigunguAptList"),
]
BASIS_EPS = [
    ("https://apis.data.go.kr/1613000/AptBasisInfoServiceV6/getAphusBassInfoV6"),
    ("https://apis.data.go.kr/1613000/AptBasisInfoServiceV5/getAphusBassInfoV5"),
    ("https://apis.data.go.kr/1613000/AptBasisInfoServiceV4/getAphusBassInfoV4"),
]
TIME_BUDGET_SEC = 480
DETAIL_EPS = [e.replace("Bass", "Dtl") for e in BASIS_EPS]
RECAP_EPS = ["https://apis.data.go.kr/1613000/BldRgstHubService/getBrRecapTitleInfo"]
TITLE_EPS = ["https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"]


def get(url, key, params):
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    full = f"{url}?serviceKey={k}&{urllib.parse.urlencode(params)}"
    for attempt in range(2):
        try:
            with urllib.request.urlopen(full, timeout=15) as r:
                body = r.read()
            break
        except urllib.error.HTTPError as e:
            snippet = e.read()[:300].decode("utf-8", "replace")
            raise RuntimeError(f"HTTP {e.code}: {snippet}") from None
        except Exception:  # noqa: BLE001  연결 끊김은 재시도
            if attempt == 1:
                raise
            time.sleep(3 * (attempt + 1))
    s = body.strip()
    if s.startswith(b"{"):
        d = json.loads(s)
        resp = d.get("response", d)
        code = str(resp.get("header", {}).get("resultCode", "00"))
        if code not in ("00", "000"):
            raise RuntimeError(f"{code} {resp.get('header', {}).get('resultMsg')}")
        body_ = resp.get("body", {})
        items = body_.get("items", [])
        if isinstance(items, dict):
            items = items.get("item", [])
        if isinstance(items, dict):
            items = [items]
        if not items and isinstance(body_.get("item"), dict):
            items = [body_["item"]]
        return items, int(body_.get("totalCount") or len(items))
    root = ET.fromstring(s)
    code = (root.findtext("header/resultCode") or root.findtext(".//returnReasonCode") or "00").strip()
    if code not in ("00", "000"):
        raise RuntimeError(f"{code} {root.findtext('header/resultMsg') or root.findtext('.//returnAuthMsg')}")
    items = [{c.tag: (c.text or "").strip() for c in it} for it in root.findall(".//item")]
    return items, int(root.findtext(".//totalCount") or len(items))


def to_int(v):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return 0


def first_working(eps, key, params):
    last = None
    for ep in eps:
        try:
            return ep, get(ep, key, params)
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  {ep.split('/')[-2]} 실패: {e}", file=sys.stderr)
    raise RuntimeError(f"모든 엔드포인트 실패: {last}")


def main():
    key = os.environ.get("MOLIT_API_KEY", "").strip()
    if not key:
        sys.exit("MOLIT_API_KEY 환경변수가 없습니다.")
    areas = json.loads((ROOT / "config" / "areas.json").read_text(encoding="utf-8"))
    dong_filter = {k: v for k, v in areas.get("dong_filter", {}).items() if not k.startswith("_")}
    db = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    today = date.today()

    # 1) 시군구별 단지 목록
    try:
        list_ep = None
        for sgg, gu in {**areas["districts"], **{k: v for k, v in areas.get("watch_districts", {}).items() if not k.startswith("_")}}.items():
            page, n = 1, 0
            while True:
                if list_ep is None:
                    list_ep, (items, total) = first_working(LIST_EPS, key, {"sigunguCode": sgg, "pageNo": page, "numOfRows": 1000, "_type": "json"})
                else:
                    items, total = get(list_ep, key, {"sigunguCode": sgg, "pageNo": page, "numOfRows": 1000, "_type": "json"})
                for it in items:
                    code = it.get("kaptCode")
                    if not code:
                        continue
                    if gu in dong_filter and (it.get("as3") or it.get("as4") or "") not in dong_filter[gu]:
                        continue  # 일부 동만 보는 구는 그 동 단지만
                    rec = db.setdefault(code, {})
                    rec.update({"kaptCode": code, "name": it.get("kaptName", ""), "gu": gu,
                                "dong": it.get("as3") or it.get("as4") or "", "bjdCode": str(it.get("bjdCode", ""))})
                    n += 1
                if page * 1000 >= total or not items:
                    break
                page += 1
            print(f"{gu} 단지 목록 {n}개")
    except Exception as e:  # noqa: BLE001
        print(f"::warning::단지 목록 API 실패({e}). 이미 받은 목록으로 세부 정보 수집은 계속합니다.")
        OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
        if not db:
            return

    # 2) 단지별 상세 정보 - 바뀌지 않는 정보라 빠진 항목만 한 번씩 받는다
    #    기본(세대수·시공사·유형·주소), 상세(주차대수), 건축물대장(용적률)
    # 세대수 교차검증은 후보 여부가 단지 정보로 갈리는 단지만 (build_site.py 가 적어 둔 목록)
    vt_path = ROOT / "data" / "verify_targets.json"
    targets = set(json.loads(vt_path.read_text(encoding="utf-8"))) if vt_path.exists() else set()

    def needs(r):
        return [k for k, done in (("basis", "kind" in r), ("detail", "parkingChecked" in r),
                                  ("far", "farChecked" in r),
                                  ("verify", "verifyChecked" in r or r.get("kaptCode") not in targets)) if not done]

    # 기본 정보가 빠진 새 단지를 먼저, 검증용(verify)만 남은 단지는 나중에
    todo = sorted((c for c, r in db.items() if needs(r)), key=lambda c: needs(db[c]) == ["verify"])
    print(f"추가 정보가 필요한 단지 {len(todo)}개", flush=True)
    errors = defaultdict(int)

    def one(code):
        rec = dict(db[code])
        for part in needs(rec):
            try:
                if part == "basis":
                    it = call_cached("basis", BASIS_EPS, key, {"kaptCode": code, "_type": "json"})
                    if it:
                        rec.update({
                            "households": to_int(it.get("kaptdaCnt") or it.get("hoCnt")),
                            "builder": it.get("kaptBcompany", "") or "",
                            "developer": it.get("kaptAcompany", "") or "",
                            "useDate": str(it.get("kaptUsedate", "") or ""),
                            "dongCount": it.get("kaptDongCnt", ""),
                            "kind": it.get("codeAptNm", "") or "",
                            "addr": it.get("kaptAddr", "") or "",
                            "infoDate": today.isoformat(),
                        })
                elif part == "detail":
                    it = call_cached("detail", DETAIL_EPS, key, {"kaptCode": code, "_type": "json"})
                    if it is not None:
                        rec["parking"] = to_int(it.get("kaptdPcnt")) + to_int(it.get("kaptdPcntu"))
                        rec["parkingChecked"] = True
                elif part == "verify":
                    # 세대수 검증용: K-apt 의 세대수(kaptdaCnt)·호수(hoCnt)를 따로, 건축물대장 총괄표제부의 세대수·주차수도 받아 둔다
                    it = call_cached("basis", BASIS_EPS, key, {"kaptCode": code, "_type": "json"})
                    if it:
                        rec["kaptdaCnt"], rec["hoCnt"] = to_int(it.get("kaptdaCnt")), to_int(it.get("hoCnt"))
                    if rec.get("addr") and rec.get("bjdCode"):
                        rec["bld"] = fetch_recap(key, rec)
                    rec["verifyChecked"] = True
                elif part == "far" and rec.get("addr") and rec.get("bjdCode"):
                    rec["far"] = fetch_far(key, rec)
                    rec["farChecked"] = True
            except Exception as e:  # noqa: BLE001
                errors[f"{part}: {str(e)[:120]}"] += 1
        return code, rec

    deadline = time.time() + TIME_BUDGET_SEC
    done = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(one, c) for c in todo]
        for fut in as_completed(futs):
            if time.time() > deadline:
                print("시간 제한 도달, 나머지는 다음 실행에서 이어서 받습니다.", flush=True)
                for f_ in futs:
                    f_.cancel()
                break
            code, rec = fut.result()
            db[code] = rec
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(todo)}", flush=True)
                OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in sorted(errors.items(), key=lambda x: -x[1])[:8]:
        print(f"  오류 {v}건 - {k}", flush=True)
    left = sum(1 for r in db.values() if needs(r))
    print(f"추가 정보 처리 {done}개, 아직 빠진 단지 {left}개", flush=True)
    OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")


WORKING = {}
SEEN_KEYS = set()


def call_cached(name, eps, key, params):
    """동작하는 엔드포인트를 한 번 찾으면 계속 그걸 쓴다. 첫 응답의 항목명은 로그에 남긴다."""
    order = [WORKING[name]] if name in WORKING else eps
    last = None
    for ep in order:
        try:
            items, _ = get(ep, key, params)
            WORKING[name] = ep
            it = items[0] if items else None
            if it and name not in SEEN_KEYS:
                SEEN_KEYS.add(name)
                print(f"{name} 응답 항목 ({ep.split('/')[-1]}): {', '.join(sorted(it.keys()))}", flush=True)
            return it
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(last)


def parse_bun_ji(addr, dong):
    """'서울특별시 마포구 아현동 777 마포래미안푸르지오' -> ('0', '0777', '0000')"""
    tail = addr.split(dong, 1)[1] if dong and dong in addr else addr
    m = re.search(r"(산\s*)?(\d+)(?:-(\d+))?", tail)
    if not m:
        return None
    return ("1" if m.group(1) else "0", f"{int(m.group(2)):04d}", f"{int(m.group(3) or 0):04d}")

def fetch_recap(key, rec):
    """건축물대장 총괄표제부(없으면 표제부)의 세대수·주차수 요약"""
    parsed = parse_bun_ji(rec["addr"], rec.get("dong"))
    if not parsed:
        return None
    plat, bun, ji = parsed
    params = {"sigunguCd": rec["bjdCode"][:5], "bjdongCd": rec["bjdCode"][5:10], "platGbCd": plat,
              "bun": bun, "ji": ji, "numOfRows": 100, "pageNo": 1, "_type": "json"}
    for name, eps in (("recap", RECAP_EPS), ("title", TITLE_EPS)):
        it = call_cached(name, eps, key, params)
        if it is None:
            continue
        items, _ = get(WORKING[name], key, params)
        park = lambda x: sum(to_int(x.get(k)) for k in ("indrAutoUtcnt", "oudrAutoUtcnt", "indrMechUtcnt", "oudrMechUtcnt"))  # noqa: E731
        rows = [{"hhld": to_int(x.get("hhldCnt")), "ho": to_int(x.get("hoCnt")), "park": to_int(x.get("totPkngCnt")) or park(x),
                 "name": (x.get("bldNm") or "")[:40]} for x in items]
        rows = [r for r in rows if r["hhld"] or r["park"]]
        if rows:
            return {"src": name, "hhld": sum(r["hhld"] for r in rows), "park": sum(r["park"] for r in rows), "n": len(rows),
                    "names": [r["name"] for r in rows][:5]}
    return None


def fetch_far(key, rec):
    parsed = parse_bun_ji(rec["addr"], rec.get("dong"))
    if not parsed:
        return None
    plat, bun, ji = parsed
    params = {"sigunguCd": rec["bjdCode"][:5], "bjdongCd": rec["bjdCode"][5:10], "platGbCd": plat,
              "bun": bun, "ji": ji, "numOfRows": 100, "pageNo": 1, "_type": "json"}
    # 단지 전체 용적률은 총괄표제부에, 동 하나짜리 건물은 표제부에 있다
    for name, eps in (("recap", RECAP_EPS), ("title", TITLE_EPS)):
        it = call_cached(name, eps, key, params)
        if it is None:
            continue
        items, _ = get(WORKING[name], key, params)
        vals = [float(x.get("vlRat") or 0) for x in items if float(x.get("vlRat") or 0) > 0]
        if vals:
            return round(max(vals), 1)
    return None


if __name__ == "__main__":
    main()
