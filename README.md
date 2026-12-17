# 마용성 아파트 실거래가 대시보드

마포·용산·성동·동작구 아파트 실거래가를 국토교통부 API로 매일 낮 12시(KST)에 수집하고,
조건(전철역 접근성, 평지, 3인 가구 평수, 15억 이하, 양재 편도 1시간, 연식 20년 내외)별 가산점으로 순위를 매겨 GitHub Pages에 배포합니다.

## 구조
- `scripts/fetch_trades.py` 국토교통부 아파트 매매 실거래가 상세 API 수집 (최근 36개월, 최근 3개월은 매일 재수집)
- `scripts/build_site.py` 단지·평형별 집계, 필터, 가산점 계산 → `site/data.json`
- `config/scoring.json` 가산점·필수 조건 (여기 숫자만 바꾸면 점수 기준이 바뀜)
- `config/areas.json` 동별 평지 등급, 대표역/도보, 역→양재 소요시간 (추정치)
- `site/` 정적 사이트 (Chart.js 포함)
- `.github/workflows/daily.yml` 매일 KST 12:00 수집 → 커밋 → Pages 배포

## 설정
1. Settings → Secrets and variables → Actions 에 `MOLIT_API_KEY` (공공데이터포털 "국토교통부_아파트 매매 실거래가 상세 자료" 활용신청 후 받은 일반 인증키) 추가
2. 단지·역 좌표는 OpenStreetMap(Overpass API)에서 키 없이 받습니다 (`scripts/fetch_geo.py`).
3. Settings → Pages → Source 를 "GitHub Actions" 로 설정
4. Actions 탭에서 워크플로를 한 번 수동 실행(Run workflow)
