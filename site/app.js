(function guidePopup() {
  const dlg = document.getElementById("guide");
  const open = () => { dlg.showModal(); dlg.querySelector(".g-body").scrollTop = 0; };
  const close = () => { dlg.close(); localStorage.setItem("guideSeen", "1"); };
  document.getElementById("guideOpen").addEventListener("click", open);
  document.getElementById("guideClose").addEventListener("click", close);
  dlg.addEventListener("cancel", () => localStorage.setItem("guideSeen", "1"));  // Esc 키
  dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });  // 바깥 영역 클릭
  if (!localStorage.getItem("guideSeen")) open();  // 처음 방문하면 자동으로 띄움
})();

(async function () {
  const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
  const GU_COLOR = { "마포구": "--series-1", "용산구": "--series-2", "성동구": "--series-3", "동작구": "--series-4", "강서구": "--series-5", "영등포구": "--series-6" };
  const won = (m) => {
    if (m == null) return "-";
    const eok = Math.floor(m / 10000), rest = m % 10000;
    return (eok ? eok + "억" : "") + (rest ? " " + rest.toLocaleString() : "");
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  const data = await (await fetch("data.json", { cache: "no-store" })).json();
  const cfg = data.config;

  document.getElementById("meta").textContent =
    `최신 신고 계약일 ${data.latestTradeDate} · 출처: 국토교통부 실거래가 공개시스템(공공데이터포털)`;
  document.getElementById("updated").textContent = `매일 12:00 (최근 ${data.generatedAt.slice(5, 16).replace("-", ".")})`;
  document.getElementById("kicker").textContent = `서울 아파트 매수 검토 보고서 · ${data.generatedAt.slice(0, 10).replaceAll("-", ". ")}.`;

  // ---- 타일
  const items = data.items;
  const minPrice = items.length ? Math.min(...items.map((i) => i.price)) : null;
  document.getElementById("tiles").innerHTML = [
    ["조건 충족 후보", items.length.toLocaleString() + "개"],
    ["1위 총점", items[0] ? items[0].total + "점" : "-"],
    ["후보 최저가", won(minPrice)],
    ["수집 거래(3년)", data.tradeCount.toLocaleString() + "건"],
  ].map(([k, v]) => `<div class="tile"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");

  // ---- 공통 차트 옵션
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = css("--text-secondary");
  Chart.defaults.borderColor = css("--grid");
  const tooltip = {
    mode: "index", intersect: false,
    callbacks: { label: (c) => `${c.dataset.label}: ${won(c.parsed.y)}` + (c.raw && c.raw.n ? ` (${c.raw.n}건)` : "") },
  };
  const yAxis = { ticks: { callback: (v) => (v / 10000).toFixed(1) + "억" }, grid: { color: css("--grid") } };

  // ---- 구별 추이
  const months = [...new Set(Object.values(data.district).flat().map((d) => d.m))].sort();
  new Chart(document.getElementById("districtChart"), {
    type: "line",
    data: {
      labels: months,
      datasets: Object.entries(data.district).map(([gu, rows]) => {
        const map = Object.fromEntries(rows.map((r) => [r.m, r]));
        return {
          label: gu === "강서구" ? "강서구(마곡·염창·등촌)" : gu === "영등포구" ? "영등포구(양평동)" : gu, borderColor: css(GU_COLOR[gu]), backgroundColor: css(GU_COLOR[gu]),
          borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, tension: 0.25, spanGaps: true,
          data: months.map((m) => ({ x: m, y: map[m] ? map[m].median : null, n: map[m] ? map[m].n : 0 })),
        };
      }),
    },
    options: {
      maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { tooltip, legend: { position: "top", align: "start", labels: { usePointStyle: true, boxHeight: 6 } } },
      scales: { y: yAxis, x: { grid: { display: false }, ticks: { maxTicksLimit: 12 } } },
    },
  });
  document.getElementById("districtTable").innerHTML =
    `<table><thead><tr><th>월</th>${Object.keys(data.district).map((g) => `<th class="r">${g}</th>`).join("")}</tr></thead><tbody>` +
    months.slice().reverse().map((m) => `<tr><td>${m}</td>${Object.values(data.district).map((rows) => {
      const r = rows.find((x) => x.m === m); return `<td class="r">${r ? won(r.median) + ` <span class="small">${r.n}건</span>` : "-"}</td>`;
    }).join("")}</tr>`).join("") + "</tbody></table>";

  // ---- 후보 목록
  const fSort = document.getElementById("fSort"),
    fDong = document.getElementById("fDong"), fApt = document.getElementById("fApt");
  const uniq = (arr) => [...new Set(arr)].sort((a, b) => a.localeCompare(b, "ko"));
  // values: [값, 보이는 글자] 쌍 또는 문자열
  const fill = (sel, values) => {
    const keep = sel.value;
    const pairs = values.map((v) => (Array.isArray(v) ? v : [v, v]));
    sel.innerHTML = `<option value="">전체</option>` + pairs.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
    sel.value = pairs.some(([v]) => v === keep) ? keep : "";
  };
  const dongKey = (i) => `${i.gu} ${i.umdNm}`;
  // 동 → 단지 순서로 선택지를 좁힌다 (지금 후보에 있는 것만)
  function refreshOptions() {
    fill(fDong, uniq(items.map(dongKey)));  // "마포구 아현동"처럼 구까지 함께 표시
    const inDong = items.filter((i) => !fDong.value || dongKey(i) === fDong.value);
    const apts = new Map(inDong.map((i) => [i.aptNm, `${i.aptNm} (${dongKey(i)})`]));
    fill(fApt, [...apts.entries()].sort((a, b) => a[0].localeCompare(b[0], "ko")));
  }
  const listEl = document.getElementById("list");
  let selected = null;

  const SHORT = { station: "역", price: "가격", commute: "통근", builder: "시공", age: "연식", flat: "평지", size: "평수" };
  // 100점 한 줄 막대: 항목별 획득 점수를 이어 붙이고, 남은 칸은 회색
  const SEG = { station: "#8aa5c8", price: "#d3a185", builder: "#8bb8a9", age: "#d4bf8a", commute: "#a99fc8", flat: "#c99a9a", size: "#a3a8ae" };
  function stackBar(i) {
    const ks = Object.keys(cfg.weights);
    return `<div class="sbar" role="img" aria-label="점수 구성">` + ks.map((k) => {
      const v = i.scores[k] ?? 0;
      return `<span style="width:${v}%;background:${SEG[k]}" title="${esc(cfg.weights[k].label)} ${v}/${cfg.weights[k].max}"></span>`;
    }).join("") + `</div><div class="sleg">` + ks.map((k) =>
      `<span title="${esc(cfg.weights[k].label)} ${i.scores[k] ?? 0}/${cfg.weights[k].max}"><i style="background:${SEG[k]}"></i>${SHORT[k]} ${i.scores[k] ?? 0}</span>`).join("") + `</div>`;
  }
  const shortBuilder = (s) => (s || "").replace(/주식회사|\(주\)|㈜/g, "").trim();

  const asOf = Date.parse(data.generatedAt.slice(0, 10));
  // 가장 최근 중개거래 경과일: 6개월(182일) 넘으면 노란 경고, 3개월(91일) 넘으면 회색 경고
  const staleBadge = (i) => {
    const days = (asOf - Date.parse(i.priceDate)) / 86400000;
    if (days > 182) return ` <span class="stale stale-6" title="실거래 6개월 이상 경과">⚠ 6개월+</span>`;
    if (days > 91) return ` <span class="stale stale-3" title="실거래 3개월 이상 경과">⚠ 3개월+</span>`;
    return "";
  };

  function render() {
    const key = fSort.value;
    let rows = items.filter((i) => (!fDong.value || dongKey(i) === fDong.value) && (!fApt.value || i.aptNm === fApt.value));
    rows = rows.slice().sort((a, b) => key === "total" ? b.total - a.total : key === "age" ? a.age - b.age : a[key] - b[key]);
    listEl.innerHTML = rows.map((i) => `
      <article class="apt ${selected === i.id ? "sel" : ""}" data-id="${esc(i.id)}" tabindex="0">
        <div class="apt-head">
          <span class="rank">${items.indexOf(i) + 1}</span>
          <b class="apt-nm">${esc(i.aptNm)}</b>${staleBadge(i)}
          <div class="apt-score"><b>${i.total}</b><span class="small">/100</span></div>
        </div>
        <div class="apt-loc small">${esc(i.gu)} ${esc(i.umdNm)} · ${i.area}㎡ (${i.pyeong}평)</div>
        <div class="apt-price"><b>${won(i.price)}</b>${i.overTarget ? ` <span class="tag">예산 초과</span>` : ""}
          <span class="small">${i.priceDate.slice(2).replace(/-/g, ".")} 중개</span>
          ${i.suspiciousCount ? `<div class="small warn">⚠ 직거래 의심 거래 ${i.suspiciousCount}건은 가격 판단에서 뺐어요</div>` : ""}</div>
        <dl class="apt-grid">
          <div><dt>🚇 ${esc(i.station ?? "-")}</dt><dd>도보 ${i.walk}분</dd></div>
          <div><dt>양재</dt><dd>${i.commute}분</dd></div>
          <div><dt>준공</dt><dd>${i.buildYear} (${i.age}년차)</dd></div>
          <div><dt>세대수</dt><dd>${i.households ? i.households.toLocaleString() : "?"}</dd></div>
          <div><dt>시공</dt><dd>${esc(shortBuilder(i.builder) || "?")}</dd></div>
          <div><dt>주차</dt><dd>${i.parkingPerHousehold ?? "?"}대</dd></div>
          <div><dt>용적률</dt><dd>${i.far != null ? i.far + "%" : "?"}</dd></div>
          <div><dt>평지</dt><dd>${Math.round(i.flat * 100)}%</dd></div>
        </dl>
        ${stackBar(i)}
      </article>`).join("") || `<p class="small">조건에 맞는 단지가 없습니다.</p>`;
  }
  [fDong, fApt].forEach((el) => el.addEventListener("change", () => { refreshOptions(); render(); }));
  fSort.addEventListener("change", render);
  document.getElementById("fReset").addEventListener("click", () => {
    fDong.value = fApt.value = ""; fSort.value = "total"; refreshOptions(); render();
  });
  refreshOptions();
  listEl.addEventListener("click", (e) => {
    const card = e.target.closest("[data-id]");
    if (card) showDetail(card.dataset.id);
  });
  listEl.addEventListener("keydown", (e) => {
    const card = e.target.closest("[data-id]");
    if (card && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); showDetail(card.dataset.id); }
  });
  // ---- 최근에 제외된 곳
  (function drops() {
    const ds = data.recentDrops || [];
    const row = (d) => `<li><span class="dr-name"><b>${esc(d.aptNm)}</b> <span class="small">${d.pyeong}평 · ${esc(d.gu)} ${esc(d.umdNm)}${d.lastPrice ? ` · <span class="dr-pr">${won(d.lastPrice)} <span class="dr-date-s">${d.lastDate.slice(2).replace(/-/g, ".")}</span></span>` : ""}</span></span><span class="dr-why">${esc(d.reason)}</span><span class="dr-date small">${d.date.slice(5).replace("-", ".")}</span></li>`;
    document.getElementById("dropList").innerHTML = ds.length
      ? `<ul class="drops">${ds.slice(0, 15).map(row).join("")}</ul>` +
        (ds.length > 15 ? `<details class="more"><summary>${ds.length - 15}곳 더 보기</summary><ul class="drops">${ds.slice(15).map(row).join("")}</ul></details>` : "")
      : `<p class="small">최근 3개월 동안 후보에서 빠진 단지가 없어요.</p>`;
  })();

  // ---- 눈여겨 볼 부동산
  (function watch() {
    const ws = data.watch || [], W = cfg.watch || {}, F = cfg.filters;
    document.getElementById("watchNote").textContent =
      `${["서초구", "송파구", "동작구", "마포구", "용산구", "성동구"].join("·")} · 1년 전(9~15개월 전) 중개거래 중위가 대비 최근 3개월 중위가가 ${W.min_drop_pct ?? 5}% 이상 내린 단지·평형 (양쪽 모두 ${W.min_trades ?? 2}건 이상) · 조건: 전용 ${F.min_area_m2}㎡ 이상, ${F.min_households}세대 이상, 주차 ${F.min_parking_per_household}대/세대 이상, ${F.max_age_years}년 이내`;
    // 중위가를 낸 거래들의 기간: 같은 날이면 하나, 아니면 처음~끝 (YY.MM.DD)
    const fd = (d) => d.slice(2).replace(/-/g, ".");
    const span = (r) => !r ? "" : r[0] === r[1] ? fd(r[0]) : `${fd(r[0])}~${fd(r[1])}`;
    const row = (w) => `<li data-id="${esc(w.id)}" tabindex="0"><span class="dr-name"><b>${esc(w.aptNm)}</b> <span class="small">${w.pyeong}평 · ${esc(w.gu)} ${esc(w.umdNm)}</span></span>` +
      `<span class="wt-chg"><span class="small">${won(w.basePrice)} <span class="wt-d">${span(w.baseDates)}</span> →</span> <span>${won(w.recentPrice)} <span class="wt-d">${span(w.recentDates)}</span></span> <b class="wt-pct-in">${w.change}%</b></span><b class="wt-pct">${w.change}%</b>` +
      `<span class="small wt-meta">${w.households ? w.households.toLocaleString() + "세대" : "세대수 ?"} · 주차 ${w.parkingPerHousehold ?? "?"} · ${w.age}년차</span></li>`;
    const el = document.getElementById("watchList");
    el.innerHTML = ws.length ? `<ul class="drops watch">${ws.map(row).join("")}</ul>` : `<p class="small">지금은 조건에 맞는 곳이 없어요.</p>`;
    el.addEventListener("click", (e) => { const r = e.target.closest("[data-id]"); if (r) showDetail(r.dataset.id); });
    el.addEventListener("keydown", (e) => { const r = e.target.closest("[data-id]"); if (r && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); showDetail(r.dataset.id); } });
  })();

  // ---- 서울 시세 동향
  (function trend() {
    const T = data.trend;
    if (!T) { document.getElementById("trendSec").hidden = true; return; }
    const R = T.rone && T.rone.series && T.rone.series["서울"] ? T.rone : null;
    const S = T.seoul, G = T.gus;
    const ALL = ["강남구", "서초구", "송파구", "용산구", "성동구", "마포구", "광진구", "강동구", "영등포구", "동작구", "양천구", "종로구", "중구", "서대문구", "동대문구", "강서구", "은평구", "성북구", "관악구", "구로구", "노원구", "중랑구", "강북구", "금천구", "도봉구"];
    const has = (g) => G[g] && G[g].months >= 24;
    const pct = (x, d = 1) => x == null ? "-" : x === 0 ? "0.0%" : `<span class="${x >= 0 ? "up" : "dn"}">${x >= 0 ? "▲" : "▼"} ${Math.abs(x).toFixed(d)}%</span>`;
    const ym = (m) => m.replace("-", ".");
    const eok = (v) => v == null ? "-" : (v / 10000).toFixed(1) + "억";
    const nGu = ALL.filter(has).length;
    const rs = R ? R.series["서울"] : null;
    document.getElementById("trKpis").innerHTML = [
      ["서울 평당 중위가", S.ppy ? `${S.ppy.toLocaleString()}만<small style="font-size:13px;font-weight:500">/평</small>` : "-", `${ym(T.window[0])}~${ym(T.window[1])} 실거래`],
      ["전월 대비", rs ? pct(rs.mom, 2) : pct(S.mom), rs ? `공식 지수 · ${ym(rs.last)}` : `같은 단지 비교 · ${ym(T.window[1])}`],
      ["1년 전 대비", rs ? pct(rs.yoy, 2) : pct(S.yoy), rs ? `공식 지수 · 같은 단지 비교 ${S.yoy == null ? "-" : (S.yoy > 0 ? "+" : "") + S.yoy + "%"}` : `같은 단지 비교 · ${S.yoyPairs}쌍`],
      ["최근 3개월 거래량", S.n3.toLocaleString() + "건", `${ym(T.window[0])}~${ym(T.window[1])} · 중개거래`],
    ].map(([l, v, s]) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
    document.getElementById("trNote").textContent =
      `평당가 = 거래가 ÷ (전용면적÷3.3㎡)의 중간값 · ${ym(T.current)}은 신고 기간(최대 30일)이 남아 집계 중이라 비교에서 뺐어요` +
      (nGu < 25 ? ` · 실거래는 지금 ${nGu}/25개 구가 3년치 수집을 마쳤고, 나머지는 매일 이어서 받아요` : "") +
      (R ? ` · 공식 지수: 한국부동산원 ${R.table}` : " · 공식 지수는 아직 받지 못했어요");

    // 기간·평형 선택 → 지도·순위표
    const PER = [["12", "1년"], ["9", "9개월"], ["6", "6개월"], ["3", "3개월"], ["1", "1개월"]];
    const SIZE = [["all", "전체"], ["20", "20평대", "전용 50~75㎡"], ["30", "30평대", "전용 75~99㎡"], ["40", "40평대 이상", "전용 99㎡ 이상"]];
    let per = "12", size = "all";
    const ctrl = document.getElementById("trCtrl");
    const POS = { "은평구": [2, 0], "종로구": [3, 0], "성북구": [4, 0], "강북구": [5, 0], "도봉구": [6, 0], "강서구": [0, 1], "마포구": [1, 1], "서대문구": [2, 1], "중구": [3, 1], "동대문구": [4, 1], "중랑구": [5, 1], "노원구": [6, 1], "양천구": [0, 2], "영등포구": [1, 2], "용산구": [2, 2], "성동구": [3, 2], "광진구": [4, 2], "강동구": [5, 2], "구로구": [0, 3], "동작구": [1, 3], "관악구": [2, 3], "서초구": [3, 3], "강남구": [4, 3], "송파구": [5, 3], "금천구": [1, 4] };
    const BASE = [-5, -2, 2, 5, 10, 20], SCALE = { "12": 1, "9": .75, "6": .5, "3": .3, "1": .15 };
    const PAL = ["#4f86d9", "#9dbbe9", "#efefef", "#f4b7ae", "#ea8476", "#d9564a", "#b3302a"];
    const short = (g) => ({ "서대문구": "서대문", "동대문구": "동대문", "영등포구": "영등포" })[g] || g.replace(/구$/, "");
    const MIN_PAIRS = 10;
    const winText = () => per === "1" ? `${ym(T.last)} vs 1개월 전` : `${ym(T.window[0])}~${ym(T.window[1])} vs ${PER.find((x) => x[0] === per)[1]} 전`;
    function renderCmp() {
      ctrl.innerHTML = `<div class="tr-mode">${PER.map(([k, l]) => `<button data-p="${k}" class="${per === k ? "on" : ""}">${l}</button>`).join("")}</div>` +
        `<div class="tr-mode">${SIZE.map(([k, l, r]) => `<button data-s="${k}" class="${size === k ? "on" : ""}" ${r ? `title="${r}"` : ""}>${l}${r ? `<small> ${r}</small>` : ""}</button>`).join("")}</div>` +
        (per === "1" || per === "3" ? `<p class="note tr-warn">⚠ ${per}개월 비교는 거래가 적고 최근 달은 신고(최대 30일)가 덜 끝나서 값이 크게 흔들릴 수 있어요. 비교 쌍이 ${MIN_PAIRS}개 미만인 구는 흐리게 표시해요.</p>` : "");
      const thr = BASE.map((x) => Math.round(x * SCALE[per] * 10) / 10);
      const col = (v) => PAL[thr.findIndex((t) => v < t) === -1 ? 6 : thr.findIndex((t) => v < t)];
      const sizeLabel = SIZE.find((x) => x[0] === size);
      document.getElementById("trMapHint").textContent = `같은 단지·평형 비교 · ${winText()} · ${sizeLabel[1]}${sizeLabel[2] ? ` (${sizeLabel[2]})` : ""}`;
      let tg = "";
      for (let r = 0; r < 5; r++) for (let c = 0; c < 7; c++) {
        const g = Object.keys(POS).find((k) => POS[k][0] === c && POS[k][1] === r);
        if (!g) { tg += "<div></div>"; continue; }
        const [v, n] = has(g) ? G[g].size[size].chg[per] : [null, 0];
        tg += v == null ? `<div class="tile na" title="${g}: 비교할 거래 부족 (${n}쌍)"><b>${short(g)}</b><span>${has(g) ? "거래 부족" : "수집 중"}</span></div>`
          : `<div class="tile ${n < MIN_PAIRS ? "few" : ""}" style="background:${col(v)};${Math.abs(v) >= thr[4] ? "color:#fff" : ""}" title="${g} ${v}% (${n}쌍)"><b>${short(g)}</b><span>${v > 0 ? "+" : ""}${v}%</span></div>`;
      }
      document.getElementById("trMap").innerHTML = tg;
      const lab = (a, b) => a == null ? `${b}% 미만` : b == null ? `+${a}% 이상` : `${a > 0 ? "+" : ""}${a}~${b > 0 ? "+" : ""}${b}%`;
      document.getElementById("trLeg").innerHTML = PAL.map((c, i) => `<span><i style="background:${c}"></i> ${lab(i ? thr[i - 1] : null, i < 6 ? thr[i] : null)}</span>`).join("");
      // 순위표
      document.getElementById("trRankHint").textContent = `${winText()} · ${sizeLabel[1]} · 변동 순`;
      const rows = ALL.map((g) => [g, has(g) ? G[g].size[size] : null]).sort((a, b) => (b[1]?.chg[per][0] ?? -999) - (a[1]?.chg[per][0] ?? -999));
      const pl = PER.find((x) => x[0] === per)[1];
      document.getElementById("trRank").innerHTML = `<thead><tr><th>구</th><th>평당가(만원)</th><th>중위가</th><th>${pl}(같은 단지)</th>${R ? `<th>${pl}(공식 지수${size === "all" ? "" : "·전체 면적"})</th>` : ""}<th>16.5억 이하</th><th class="hm">거래량</th></tr></thead><tbody>` +
        rows.map(([g, r], k) => {
          if (!r) return `<tr class="na"><td>${g}</td><td colspan="${R ? 6 : 5}" style="text-align:left">수집 중</td></tr>`;
          const [v, n] = r.chg[per];
          return `<tr class="${v == null || n < MIN_PAIRS ? "few" : ""}"><td>${k + 1}. ${g}</td><td>${r.ppy?.toLocaleString() ?? "-"}</td><td>${eok(r.price)}</td><td>${pct(v)} <span class="pairs">${n}쌍</span></td>${R ? `<td>${pct(R.series[g]?.chg?.[per], 2)}</td>` : ""}<td>${r.under ?? "-"}%</td><td class="hm">${r.n3}</td></tr>`;
        }).join("") + "</tbody>";
    }
    ctrl.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; if (b.dataset.p) per = b.dataset.p; if (b.dataset.s) size = b.dataset.s; renderCmp(); });
    renderCmp();

    // 추이 그래프
    const SER = ["--series-1", "--series-2", "--series-3", "--series-4", "--series-5"].map(css);
    let mode = R ? "rone" : "ppy", on = ["서울", "마포구", "송파구"];
    const avail = (g) => mode === "rone" ? !!(R && R.series[g]) : (g === "서울" || has(g));
    // 공식 지수는 서울(월간 표)과 구(주간 표)의 기준시점이 달라서, 그래프 첫 달을 100으로 맞춰 비교한다
    // 보이는 구간의 첫 달을 100으로 맞춘다
    const rebased = (d, from) => { const b = d.find((x) => x.m >= from) || d[0]; return d.map((x) => ({ m: x.m, y: x.v / b.v * 100 })); };
    const series = (g, from) => mode === "rone" ? rebased(R.series[g].data, from) : (g === "서울" ? S : G[g]).monthly.map((x) => ({ m: x.m, y: x.ppy }));
    const months = S.monthly.map((x) => x.m);
    const modeEl = document.getElementById("trMode"), chipsEl = document.getElementById("trChips");
    const RANGES = [["all", "3년"], ["12", "1년"], ["9", "9개월"], ["6", "6개월"], ["3", "3개월"]];
    let range = "all";
    const rangeEl = document.getElementById("trRange");
    const cut = (labels) => range === "all" ? labels : labels.slice(-(+range + 1));  // N개월 변화를 보려면 N+1개 점
    let pc, vc;
    function draw() {
      rangeEl.innerHTML = RANGES.map(([k, l]) => `<button data-r="${k}" class="${range === k ? "on" : ""}">${l}</button>`).join("");
      modeEl.innerHTML = `<button data-m="rone" class="${mode === "rone" ? "on" : ""}" ${R ? "" : "disabled"}>공식 지수</button><button data-m="ppy" class="${mode === "ppy" ? "on" : ""}">평당 중위가</button>`;
      on = on.filter(avail);
      chipsEl.innerHTML = ["서울", ...ALL].map((g) => { const i = on.indexOf(g); return `<span class="${i >= 0 ? "on" : ""} ${avail(g) ? "" : "off"}" data-g="${g}">${i >= 0 ? `<i style="background:${SER[i]}"></i>` : ""}${g === "서울" ? "서울 전체" : g}</span>`; }).join("");
      // 공식 지수는 발표가 늦어 실거래보다 끝 달이 이를 수 있다. 각 그래프는 자기 데이터의 마지막 달까지 보여준다
      const all = mode === "rone" ? [...new Set(on.flatMap((g) => R.series[g].data.map((x) => x.m)))].sort() : months;
      const labels = cut(all), short = range !== "all" && +range <= 6;
      if (pc) pc.destroy();
      pc = new Chart(document.getElementById("trPrice"), {
        type: "line",
        data: { labels, datasets: on.map((g, i) => { const d = Object.fromEntries(series(g, labels[0]).map((x) => [x.m, x.y])); return { label: g === "서울" ? "서울 전체" : g, data: labels.map((m) => d[m] ?? null), borderColor: SER[i], backgroundColor: SER[i], borderWidth: 2, pointRadius: short ? 4 : range === "all" ? 0 : 2.5, pointHoverRadius: 6, tension: .25, spanGaps: true, segment: mode === "ppy" ? { borderDash: (c) => (labels[c.p1DataIndex] === T.current ? [4, 4] : undefined) } : {} }; }) },
        options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => mode === "rone" ? `${c.dataset.label} ${c.parsed.y.toFixed(2)}` : `${c.dataset.label} ${Math.round(c.parsed.y).toLocaleString()}만/평` } } },
          scales: { x: { ticks: { maxTicksLimit: short ? 7 : 6, maxRotation: 0, callback: function (v) { const m = this.getLabelForValue(v); return short ? m.slice(2).replace("-", ".") : m; } }, grid: { display: false } }, y: { grace: "5%", ticks: { callback: (v) => mode === "rone" ? v : v.toLocaleString() + "만" }, grid: { color: css("--grid") } } } },
      });
      const vm = cut(months);
      if (vc) vc.destroy();
      vc = new Chart(document.getElementById("trVol"), {
        type: "bar",
        data: { labels: vm, datasets: [{ data: vm.map((m) => S.monthly.find((x) => x.m === m)?.n ?? null), backgroundColor: vm.map((m) => (m === T.current ? "#c9c9c9" : "#9db4cf")), borderRadius: 3, maxBarThickness: 40 }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${c.parsed.y.toLocaleString()}건` } } }, scales: { x: { ticks: { maxTicksLimit: short ? 7 : 6, maxRotation: 0, callback: function (v) { const m = this.getLabelForValue(v); return short ? m.slice(2).replace("-", ".") : m; } }, grid: { display: false } }, y: { ticks: { maxTicksLimit: 3 }, grid: { color: css("--grid") } } } },
      });
      document.getElementById("trChartNote").textContent = mode === "rone"
        ? `위: 한국부동산원 아파트 매매가격지수 (보이는 구간의 첫 달=100으로 맞춤, 구는 주간 지수의 월말 값)${on.includes("서울") && R.series["서울"].data.at(-1).m < labels.at(-1) ? ` · 서울 전체는 월간 발표라 ${R.series["서울"].data.at(-1).m}까지` : ""} · 아래: 실거래 기준 서울 월별 거래량 · 마지막 막대(회색)는 집계 중`
        : `위: 월별 평당 중위가 (그달 거래된 단지 구성에 따라 출렁일 수 있어요) · 아래: 서울 월별 거래량 · 마지막 달은 집계 중`;
    }
    modeEl.addEventListener("click", (e) => { const m = e.target.closest("[data-m]"); if (m && !m.disabled) { mode = m.dataset.m; draw(); } });
    chipsEl.addEventListener("click", (e) => { const g = e.target.closest("[data-g]")?.dataset.g; if (!g || !avail(g)) return; on = on.includes(g) ? on.filter((x) => x !== g) : [...on, g].slice(-5); draw(); });
    rangeEl.addEventListener("click", (e) => { const b = e.target.closest("[data-r]"); if (b) { range = b.dataset.r; draw(); } });
    draw();

  })();

  render();
  if (location.hash.length > 1) setTimeout(() => showDetail(decodeURIComponent(location.hash.slice(1))), 0);

  const ex = Object.entries(data.excluded || {});
  document.getElementById("excluded").textContent = ex.length
    ? "제외된 59~85㎡ 평형: " + ex.map(([k, v]) => `${k} ${v}개`).join(", ") : "";

  // ---- 상세
  let detailChart;
  function showDetail(id) {
    const i = items.find((x) => x.id === id) || (data.watch || []).find((x) => x.id === id);
    if (!i) return;
    selected = id; render();
    history.replaceState(null, "", "#" + encodeURIComponent(id));
    const sec = document.getElementById("detail");
    sec.hidden = false;
    document.getElementById("dTitle").textContent = `${i.aptNm} · 전용 ${i.area}㎡ (${i.pyeong}평)`;
    // 지번 주소로 검색: 단지명만으로는 동명이 단지가 섞일 수 있어 실거래 신고 지번을 사용
    const addr = `서울특별시 ${i.gu} ${i.umdNm} ${i.jibun}`;
    const mapA = document.getElementById("dMap");
    mapA.href = "https://map.naver.com/p/search/" + encodeURIComponent(addr);
    mapA.title = `네이버 지도에서 보기 (${addr}, ${i.aptNm})`;
    mapA.setAttribute("aria-label", mapA.title);
    document.getElementById("dMeta").textContent =
      `${i.gu} ${i.umdNm} ${i.jibun} · ${i.buildYear}년 준공 · 최근 ${cfg.filters.recent_months_for_price}개월 중개거래 ${i.recentCount}건, 중위 ${won(i.recentMedian)} · 위치 정보: ${i.locSource}`;
    const w = cfg.weights;
    if (!i.scores) {  // 눈여겨 볼 부동산: 점수 대신 하락 정보
      document.getElementById("dMeta").textContent = `${i.gu} ${i.umdNm} ${i.jibun} · ${i.buildYear}년 준공 · 최근 ${cfg.filters.recent_months_for_price}개월 중개거래 ${i.recentCount}건`;
      document.getElementById("dScores").innerHTML =
        `<span class="chip">1년 전 중위 <b>${won(i.basePrice)}</b> (${i.baseN}건)</span><span class="chip">최근 3개월 중위 <b>${won(i.recentPrice)}</b> (${i.recentN}건)</span><span class="chip">변동 <b>${i.change}%</b></span>`;
    } else
    document.getElementById("dScores").innerHTML =
      Object.entries(i.scores).map(([k, v]) => `<span class="chip">${w[k].label} <b>${v}</b>/${w[k].max}</span>`).join("") +
      `<span class="chip">총점 <b>${i.total}</b>/100</span>`;

    const color = css(GU_COLOR[i.gu]);
    const ts = (d) => Date.parse(d + "T00:00:00+09:00");
    const ym = (v) => { const d = new Date(v); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
    if (detailChart) detailChart.destroy();
    detailChart = new Chart(document.getElementById("detailChart"), {
      type: "line",
      data: {
        datasets: [
          { label: "월별 중위가", data: i.monthly.map((r) => ({ x: ts(r.m + "-15"), y: r.median, n: r.n, m: r.m })),
            borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 3, tension: 0.2, spanGaps: true },
          { type: "scatter", label: "중개거래", data: i.trades.filter((t) => !t.direct && !t.sus).map((t) => ({ x: ts(t.d), d: t.d, y: t.p, f: t.f, a: t.a })),
            backgroundColor: css("--text-secondary") + "88", pointRadius: 4, pointHoverRadius: 6 },
          { type: "scatter", label: "직거래·직거래 의심(가격 판단 제외)", data: i.trades.filter((t) => t.direct || t.sus).map((t) => ({ x: ts(t.d), d: t.d, y: t.p, f: t.f, a: t.a, direct: t.direct, sus: t.sus })),
            backgroundColor: "transparent", borderColor: css("--text-secondary"), borderWidth: 1.5, pointStyle: "rectRot", pointRadius: 5, pointHoverRadius: 7 },
        ],
      },
      options: {
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "top", align: "start", labels: { usePointStyle: true, boxHeight: 6 } },
          tooltip: { callbacks: { label: (c) => c.dataset.type === "scatter"
            ? `${c.raw.d} · ${won(c.raw.y)} · ${c.raw.f}층 · ${c.raw.a}㎡${c.raw.direct ? " · 직거래" : c.raw.sus ? " · 직거래 의심" : ""}` : `${c.raw.m} 중위 ${won(c.raw.y)} (${c.raw.n}건)` } },
        },
        scales: { y: yAxis, x: { type: "linear", ticks: { maxTicksLimit: 10, callback: (v) => ym(v) }, grid: { display: false } } },
      },
    });

    document.getElementById("dTrades").innerHTML =
      `<table><thead><tr><th>계약일</th><th class="r">거래가</th><th class="r">층</th><th class="r">전용</th><th>구분</th></tr></thead><tbody>` +
      i.trades.slice().reverse().map((t) => `<tr><td>${t.d}</td><td class="r">${won(t.p)}</td><td class="r">${esc(t.f)}</td><td class="r">${t.a ?? ""}㎡</td><td class="small">${t.direct ? "직거래 · 가격 판단 제외" : t.sus ? "<b>직거래 의심</b> · 1년 시세보다 20% 이상 낮음 · 가격 판단 제외" : "중개거래"}</td></tr>`).join("") +
      "</tbody></table>";
    sec.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // ---- 기준표
  const fmtBands = (b, unit) => b.map(([lim, p]) => Array.isArray(lim) ? `${lim[0]}~${lim[1]}㎡ ${p}점` : `${lim}${unit} 이하 ${p}점`).join(" · ");
  const W = cfg.weights, F = cfg.filters;
  const EX = data.excluded || {};
  const exN = (...keys) => {
    const n = Object.entries(EX).filter(([k]) => keys.some((x) => k.includes(x))).reduce((s, [, v]) => s + v, 0);
    return n ? `${n}개 평형 제외` : "-";
  };
  const filterRows = [
    ["가격", `${won(F.max_price_manwon)} 이하`, `목표 ${won(F.target_price_manwon)} 이하, ${won(F.max_price_manwon)}까지는 허용하되 감점 · 최근 ${F.recent_months_for_price}개월 중개거래 중 가장 최근 실거래가 기준 (직거래 제외)`, exN("억 초과", "최근 거래")],
    ["전용면적", F.max_area_m2 ? `${F.min_area_m2}~${F.max_area_m2}㎡` : `${F.min_area_m2}㎡ 이상`, "3인 가구 기준은 59~85㎡ · 85㎡를 넘으면 평수 점수 감점", "-"],
    ["세대수", `${F.min_households}세대 이상`, "공동주택 단지 정보 기준", exN("세대", "단지 정보 없음")],
    ["주차", `세대당 ${Number(F.min_parking_per_household).toFixed(1)}대 이상`, "지상+지하 주차대수 ÷ 세대수", exN("주차")],
    ["용적률", `${F.max_far_percent}% 이하`, "건축물대장 기준", exN("용적률")],
    ["건물 유형", `${F.exclude_kinds.join("·")} 제외`, "공동주택 단지 정보의 단지 분류 기준", exN("주상복합")],
    ["양재 출퇴근", `편도 ${F.max_commute_min}분 이내`, "도보+전철 추정", exN("출퇴근")],
    ["연식", `${F.max_age_years}년 이하`, "준공 연도 기준 (20년 내외)", exN("연식")],
    ["지역", "마포·용산·성동·동작구 + 마곡·염창·등촌·양평동", "", "-"],
  ];
  document.getElementById("filters").innerHTML =
    `<div class="pills">${filterRows.map(([a, b]) => `<span class="pill"><span>${a}</span><b>${b}</b></span>`).join("")}</div>` +
    `<details class="more"><summary>필수 조건에 대한 상세정보</summary><div class="scroll"><table><thead><tr><th>조건</th><th>기준</th><th>설명</th><th class="r">현재 제외</th></tr></thead><tbody>` +
    filterRows.map(([a, b, c, d]) => `<tr><td>${a}</td><td><b>${b}</b></td><td class="small">${c}</td><td class="r small">${d}</td></tr>`).join("") +
    `</tbody></table></div><p class="foot">값을 받지 못한 단지(주차·용적률 "?")는 확인될 때까지 제외하지 않고 남겨 둡니다.</p></details>`;
  const rowsC = {
    station: `가장 가까운 역까지 도보 ${fmtBands(W.station.bands, "분")}`,
    price: `최근 실거래가 ${won(W.price.sweet_min_manwon)}~${won(F.target_price_manwon)}이면 만점 · 14억 아래로 1억마다 4점 감점 (${won(W.price.zero_at_manwon)} 이하 0점) · ${won(F.target_price_manwon)} 초과~${won(F.max_price_manwon)}는 ${W.price.max}점→${W.price.over_target_min_points}점으로 감점`,
    commute: `도보+전철 양재역까지 ${fmtBands(W.commute.bands, "분")}`,
    builder: `10대 건설사 12.5점 · 20위권 7.5점 · 기타 2.5점 (공동주택 단지 정보의 시공사 기준)`,
    age: fmtBands(W.age.bands, "년"),
    flat: `동 단위 평지 등급(0~100%) × ${W.flat.max}`,
    size: `${fmtBands(W.size.bands)}${F.min_area_m2 < 59 ? ` · 59㎡ 미만은 1㎡당 ${W.size.below_per_m2}점 감점` : ""} · 85㎡ 초과는 1㎡당 ${W.size.above_per_m2}점 감점 (105㎡ ${10 - 20 * W.size.above_per_m2}점, ${85 + 10 / W.size.above_per_m2}㎡ 이상 0점)`,
  };
  document.getElementById("criteria").innerHTML =
    `<div class="wlist">${Object.keys(W).map((k) => `<div class="wrow"><span class="wl">${W[k].label}</span><span class="wtrack"><span style="width:${(W[k].max / Math.max(...Object.values(W).map((x) => x.max))) * 100}%"></span></span><b>${W[k].max}점</b></div>`).join("")}</div>` +
    `<details class="more"><summary>가산점 기준에 대한 상세정보</summary><div class="scroll"><table><tbody>` +
    Object.keys(W).map((k) => `<tr><td>${W[k].label}</td><td class="r">${W[k].max}점</td><td>${rowsC[k] || ""}</td></tr>`).join("") +
    `</tbody></table></div></details>` + (data.complexInfoAvailable ? "" :
    `<p class="foot">세대수·시공사 정보를 아직 받지 못해 400세대 조건과 시공사 점수가 빠져 있습니다.</p>`);
})();
