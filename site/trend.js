// 서울 시세 동향 페이지 (trend.html)
(async function () {
  const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
  const data = await (await fetch("data.json", { cache: "no-store" })).json();
  document.getElementById("updated").textContent = (() => { const [d, t] = data.generatedAt.split(" "); const [, m, dd] = d.split("-"); return `${+m}월 ${+dd}일 ${t}`; })();
  document.getElementById("kicker").textContent = `서울 아파트 시세 동향 · ${data.generatedAt.slice(0, 10).replaceAll("-", ". ")}.`;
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

    // 알아두세요: 한국부동산원 주간·월간 지수와 실거래 거래량으로 지금 흐름을 읽는 법 (매일 자동 갱신)
    (function alert() {
      const W = T.weekly, el = document.getElementById("trAlert");
      if (!W) return;
      const sh = (g) => g.replace(/구$/, "");
      const sp = (x) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(2)}%`;
      const gs = Object.entries(W.gus).sort((a, b) => a[1].chg - b[1].chg);
      const down = gs.filter(([, r]) => r.chg < 0).length, up = gs.filter(([, r]) => r.chg > 0).length, flat = gs.length - down - up;
      const worst = gs.filter(([, r]) => r.chg < 0).slice(0, 3);
      const GANGNAM = ["강남구", "서초구", "송파구", "강동구"];
      const ledByGangnam = worst.length >= 2 && worst.slice(0, 2).every(([g]) => GANGNAM.includes(g));
      const MINE = ["동작구", "성동구", "용산구", "마포구", "강서구", "영등포구", "양천구"];
      const when = W.date ? `${W.date.slice(5).replace("-", ".")} 기준` : `${W.week.slice(0, 4)}년 ${+W.week.slice(4)}번째 주`;
      const s = W.seoul;
      let head;
      if (s && s.streak <= -3) head = `서울 아파트값이 주간 기준 ${-s.streak}주 연속 내렸어요. 약한 하락세에 들어선 초기로 볼 수 있지만, 서울 전체가 같이 내리는 건 아니에요.`;
      else if (s && s.streak < 0) head = `서울 주간 지수가 최근 ${-s.streak}주 내렸어요. 아직 추세로 보기는 일러요.`;
      else if (s && s.streak > 0) head = `서울 주간 지수는 ${s.streak}주째 오르고 있어요.`;
      else head = down >= up ? `이번 주 내린 구가 오른 구${down > up ? "보다 많아" : "만큼 많아"} 하락 쪽으로 기울고 있지만, 구마다 흐름이 달라요.` : `이번 주는 오른 구가 더 많아요.`;
      if (ledByGangnam) head += " 강남권이 하락을 이끌고 있어요.";
      const lastM = S.monthly.filter((x) => x.m < T.current), m1 = lastM[lastM.length - 1], m0 = lastM[lastM.length - 2];
      const vol = m1 && m0 && m0.n ? Math.round((m1.n / m0.n - 1) * 100) : null;
      const li = [
        `<b>주간 공식 지수</b> (${when}) ${s ? `서울 ${sp(s.chg)} · ` : ""}25개 구 중 내린 곳 ${down} · 오른 곳 ${up}${flat ? ` · 보합 ${flat}` : ""}`,
        worst.length ? `<b>크게 내린 곳</b> ${worst.map(([g, r]) => `${sh(g)} ${sp(r.chg)}`).join(", ")} · <b>관심 지역</b> ${MINE.filter((g) => W.gus[g]).map((g) => `${sh(g)} ${sp(W.gus[g].chg)}`).join(", ")}` : "",
        rs ? `<b>월간 공식 지수</b> 서울 ${ym(rs.last)} 전월 대비 ${sp(rs.mom)} · 월간 통계는 한 달 반쯤 늦게 나와요` : "",
        vol != null ? `<b>거래량</b> ${+m1.m.slice(5)}월 ${m1.n.toLocaleString()}건, ${+m0.m.slice(5)}월보다 ${Math.abs(vol)}% ${vol < 0 ? "적어요" : "많아요"} · 신고 기한이 남아 늘 수 있고, 거래가 적으면 몇 건만으로도 평균이 흔들려요` : "",
        `<b>사이트의 ‘전월 대비’만으로 판단하지 마세요.</b> 최근 달은 신고가 덜 끝났고, 평당 중위가는 그달 어떤 단지가 팔렸는지에 따라 움직여요. 같은 단지끼리 비교한 구별 변동률(위 지도, 아래 순위표)이 더 믿을 만해요.`,
        `다음 달 월간 통계까지 마이너스면 하락 전환이 더 분명해져요.`,
      ].filter(Boolean);
      el.innerHTML = `<div class="co-h"><span class="co-ic" aria-hidden="true">!</span>알아두세요</div><p class="co-lead">${head}</p><ul>${li.map((x) => `<li>${x}</li>`).join("")}</ul><p class="co-src">한국부동산원 R-ONE 주간·월간 아파트 매매가격지수, 국토교통부 실거래가 · 매일 자동 갱신 · <a href="#idxHelp" class="idx-link">공식 지수란?</a></p>`;
      el.querySelector(".idx-link").addEventListener("click", () => { document.getElementById("idxHelp").open = true; });
      el.hidden = false;
    })();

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
        (per === "1" || per === "3" ? `<p class="note tr-warn">⚠ ${per}개월 비교는 거래가 적고 최근 달은 신고(최대 30일)가 덜 끝나서 값이 크게 흔들릴 수 있어요. 비교 쌍이 ${MIN_PAIRS}개 미만인 구는 "거래 적음"으로 표시해요.</p>` : "");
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
          : `<div class="tile ${n < MIN_PAIRS ? "few" : ""}" style="background:${col(v)};${Math.abs(v) >= thr[4] ? "color:#fff" : ""}" title="${g} ${v}% (${n}쌍)"><b>${short(g)}</b><span>${v > 0 ? "+" : ""}${v}%</span>${n < MIN_PAIRS ? `<i class="few-tag">거래 적음</i>` : ""}</div>`;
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
})();
