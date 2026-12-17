#!/usr/bin/env python3
"""공동주택 단지 정보(세대수, 시공사, 사용승인일)를 K-apt 공공데이터 API로 수집한다.

- 단지 목록: 국토교통부_공동주택 단지 목록제공 서비스 (시군구별)
- 기본 정보: 국토교통부_공동주택 기본 정보제공 서비스 (단지코드별)
두 API 모두 공공데이터포털에서 '활용신청'이 되어 있어야 하며, 인증키는 MOLIT_API_KEY 를 같이 쓴다.
결과: data/complexes.json  {kaptCode: {...}}  (기본 정보는 단지가 처음 목록에 등록될 때 한 번만 수집)
API가 아직 승인 전이면 경고만 남기고 넘어간다(사이트 빌드는 계속됨).
"""
import json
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
    db = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    today = date.today()

    # 1) 시군구별 단지 목록
    try:
        list_ep = None
        for sgg, gu in areas["districts"].items():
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
                    rec = db.setdefault(code, {})
                    rec.update({"kaptCode": code, "name": it.get("kaptName", ""), "gu": gu,
                                "dong": it.get("as3") or it.get("as4") or "", "bjdCode": str(it.get("bjdCode", ""))})
                    n += 1
                if page * 1000 >= total or not items:
                    break
                page += 1
            print(f"{gu} 단지 목록 {n}개")
    except Exception as e:  # noqa: BLE001
        print(f"::warning::단지 목록 API 실패({e}). 공공데이터포털에서 '국토교통부_공동주택 단지 목록제공 서비스' 활용신청이 필요합니다.")
        OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
        return

    # 2) 단지별 기본 정보(세대수·시공사·사용승인일) - 병렬, 시간 제한
    # 세대수·시공사는 바뀌지 않는 정보라 처음 등록된 단지만 한 번 받는다
    todo = [c for c, r in db.items() if not r.get("infoDate")]
    basis_ep = None
    for code in todo[:3]:  # 동작하는 엔드포인트 찾기
        try:
            basis_ep, _ = first_working(BASIS_EPS, key, {"kaptCode": code, "_type": "json"})
            break
        except Exception as e:  # noqa: BLE001
            print(f"  기본 정보 시험 호출 실패: {e}", file=sys.stderr)
    if basis_ep is None:
        print("::warning::기본 정보 API 실패. '국토교통부_공동주택 기본 정보제공 서비스' 활용신청이 필요합니다.")
        OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
        return

    def one(code):
        items, _ = get(basis_ep, key, {"kaptCode": code, "_type": "json"})
        return code, (items[0] if items else None)

    deadline = time.time() + TIME_BUDGET_SEC
    fetched = failed = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(one, c) for c in todo]
        for fut in as_completed(futs):
            if time.time() > deadline:
                print("시간 제한 도달, 나머지는 다음 실행에서 이어서 받습니다.", flush=True)
                for f_ in futs:
                    f_.cancel()
                break
            try:
                code, it = fut.result()
            except Exception as e:  # noqa: BLE001
                failed += 1
                continue
            if not it:
                continue
            if fetched == 0:
                print("기본 정보 응답 항목:", ", ".join(sorted(it.keys())), flush=True)
            db[code].update({
                "households": to_int(it.get("kaptdaCnt") or it.get("hoCnt")),
                "builder": it.get("kaptBcompany", "") or "",
                "developer": it.get("kaptAcompany", "") or "",
                "useDate": str(it.get("kaptUsedate", "") or ""),
                "dongCount": it.get("kaptDongCnt", ""),
                "infoDate": today.isoformat(),
            })
            fetched += 1
            if fetched % 50 == 0:
                print(f"  {fetched}/{len(todo)}", flush=True)
                OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"기본 정보 갱신 {fetched}개, 실패 {failed}개, 남은 {len(todo) - fetched - failed}개", flush=True)
    OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
