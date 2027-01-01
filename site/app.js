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
  const GU_COLOR = { "마포구": "--series-1", "용산구": "--series-2", "성동구": "--series-3", "동작구": "--series-4", "강서구": "--series-5", "영등포구": "--series-6", "양천구": "--series-7" };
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
  document.getElementById("updated").textContent = (() => { const [d, t] = data.generatedAt.split(" "); const [, m, dd] = d.split("-"); return `${+m}월 ${+dd}일 ${t}`; })();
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
          label: gu === "강서구" ? "강서구(마곡·염창·등촌)" : gu === "영등포구" ? "영등포구(양평동)" : gu === "양천구" ? "양천구(목동)" : gu, borderColor: css(GU_COLOR[gu]), backgroundColor: css(GU_COLOR[gu]),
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
          <div><dt>🚇 ${esc(i.station ?? "-")}${i.stationLight ? ` <small class="lr">경전철</small>` : ""}</dt><dd>도보 ${i.walk}분</dd></div>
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
      `${["서초구", "송파구", "동작구", "마포구", "용산구", "성동구"].join("·")} · 1년 전(9~15개월 전) 중개거래 중위가 대비 최근 3개월 중위가가 ${W.min_drop_pct ?? 5}% 이상 내린 단지·평형 (양쪽 모두 ${W.min_trades ?? 2}건 이상) · 조건: 전용 ${F.min_area_m2}㎡ 이상, ${F.min_households}세대 이상, 주차 ${F.min_parking_per_household}대/세대 이상, ${F.min_build_year}년 이후 준공`;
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


  render();
  news();

  // ---- 새 소식: 최근 소식 한 줄씩 돌아가며 보여 주고, 누르면 전체 목록. 본 소식은 이 기기에 기억해 두고 새 것만 표시
  function news() {
    const N = data.news || [];
    if (!N.length) return;
    const KIND = { new: "새 후보", drop: "빠짐", trade: "새 거래", feature: "기능" };
    const key = (n) => `${n.date}|${n.kind}|${n.id || ""}|${n.tradeDate || ""}|${n.kind === "feature" ? n.text : ""}`;
    let seen = JSON.parse(localStorage.getItem("newsSeen") || "null");
    if (!seen) {  // 처음 오면 일주일 지난 소식은 읽은 것으로
      const wk = new Date(Date.now() - 7 * 864e5).toISOString().slice(0, 10);
      seen = N.filter((n) => n.date < wk).map(key);
      localStorage.setItem("newsSeen", JSON.stringify(seen));
    }
    const seenSet = new Set(seen);
    const unread = () => N.filter((n) => !seenSet.has(key(n)));
    const ids = new Set(items.map((i) => i.id));
    const bar = document.getElementById("newsBar"), line = document.getElementById("newsLine"), badge = document.getElementById("newsBadge");
    const dlg = document.getElementById("news"), list = document.getElementById("newsList");
    const tag = (n) => `<b class="nk nk-${n.kind}">${KIND[n.kind]}</b>`;
    const md = (d) => d.slice(5).replace("-", ".");
    function paintBadge() { const u = unread().length; badge.hidden = !u; badge.textContent = u > 9 ? "9+" : u; }
    // 한 줄 순환: 안 읽은 것 우선, 최대 6개
    const pri = (n) => (n.kind === "feature" ? 1 : 0);  // 단지 소식을 기능 소식보다 먼저
    const rot = [...unread(), ...N.filter((n) => seenSet.has(key(n)))].map((n, i) => [n, i]).sort((x, y) => pri(x[0]) - pri(y[0]) || x[1] - y[1]).map((x) => x[0]).slice(0, 6);
    let k = 0, timer = null;
    const show = () => { const n = rot[k % rot.length]; line.innerHTML = `${tag(n)}<span class="nt">${esc(n.text)}</span><span class="nd">${md(n.date)}</span>`; line.classList.remove("in"); void line.offsetWidth; line.classList.add("in"); };
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = () => { if (!timer && rot.length > 1 && !reduce) timer = setInterval(() => { k++; show(); }, 4000); };
    const stop = () => { clearInterval(timer); timer = null; };
    bar.addEventListener("mouseenter", stop); bar.addEventListener("mouseleave", start);
    bar.addEventListener("focus", stop); bar.addEventListener("blur", start);
    function open() {
      const isNew = new Set(unread().map(key));
      const byDate = {};
      N.forEach((n) => (byDate[n.date] ||= []).push(n));
      list.innerHTML = Object.entries(byDate).map(([d, ns]) => `<div class="nl-day">${d.replaceAll("-", ". ")}.</div><ul class="nl">${ns.map((n) => {
        const go = n.id && ids.has(n.id);
        return `<li class="${isNew.has(key(n)) ? "unread" : ""}${go ? " go" : ""}" ${go ? `data-id="${esc(n.id)}" tabindex="0" role="button"` : ""}>${tag(n)}<span>${esc(n.text)}</span></li>`;
      }).join("")}</ul>`).join("");
      dlg.showModal(); list.scrollTop = 0;
      N.forEach((n) => seenSet.add(key(n)));
      localStorage.setItem("newsSeen", JSON.stringify([...seenSet].slice(-400)));
      paintBadge();
    }
    bar.addEventListener("click", open);
    document.getElementById("newsClose").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) return dlg.close();
      const li = e.target.closest("li[data-id]");
      if (li) { dlg.close(); showDetail(li.dataset.id); }
    });
    list.addEventListener("keydown", (e) => { const li = e.target.closest("li[data-id]"); if (li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); dlg.close(); showDetail(li.dataset.id); } });
    bar.hidden = false; paintBadge(); show(); start();
  }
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
    ["연식", `${F.min_build_year}년 이후 준공`, `준공 연도 기준 · ${W.age.old_until_year}년 이전 준공은 연식 점수 ${W.age.old_points}점`, exN("연식")],
    ["지역", "마포·용산·성동·동작구 + 마곡·염창·등촌·양평·목동", "", "-"],
  ];
  document.getElementById("filters").innerHTML =
    `<div class="pills">${filterRows.map(([a, b]) => `<span class="pill"><span>${a}</span><b>${b}</b></span>`).join("")}</div>` +
    `<details class="more"><summary>필수 조건에 대한 상세정보</summary><div class="scroll"><table><thead><tr><th>조건</th><th>기준</th><th>설명</th><th class="r">현재 제외</th></tr></thead><tbody>` +
    filterRows.map(([a, b, c, d]) => `<tr><td>${a}</td><td><b>${b}</b></td><td class="small">${c}</td><td class="r small">${d}</td></tr>`).join("") +
    `</tbody></table></div><p class="foot">값을 받지 못한 단지(주차·용적률 "?")는 확인될 때까지 제외하지 않고 남겨 둡니다.</p></details>`;
  const rowsC = {
    station: `가장 가까운 역까지 도보 ${fmtBands(W.station.bands, "분")} · 경전철(신림선·우이신설선)만 서는 역은 ${W.station.light_rail_factor * 100}%만 인정 (근처 일반 전철역 점수가 더 높으면 그 역 기준)`,
    price: `최근 실거래가 ${won(W.price.sweet_min_manwon)}~${won(F.target_price_manwon)}이면 만점 · 14억 아래로 1억마다 4점 감점 (${won(W.price.zero_at_manwon)} 이하 0점) · ${won(F.target_price_manwon)} 초과~${won(F.max_price_manwon)}는 ${W.price.max}점→${W.price.over_target_min_points}점으로 감점`,
    commute: `도보+전철 양재역까지 ${fmtBands(W.commute.bands, "분")}`,
    builder: `10대 건설사 12.5점 · 20위권 7.5점 · 기타 2.5점 (공동주택 단지 정보의 시공사 기준)`,
    age: `준공 ${fmtBands(W.age.bands, "년")} · 단, ${F.min_build_year}~${W.age.old_until_year}년 준공은 ${W.age.old_points}점`,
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
