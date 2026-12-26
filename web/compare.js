// 自分の試合を、開始から青銅か鉄の時代に入るまで、複数並べる。
"use strict";
const Compare = (() => {
  const LINES = [["villagers", "町の人"], ["pop", "総人口"], ["others", "町の人以外"], ["w_food", "食料の担当"], ["w_wood", "木の担当"], ["w_gold", "金の担当"], ["food", "食料の残り"], ["wood", "木の残り"], ["gold", "金の残り"], ["got_food", "食料の採取"], ["got_wood", "木の採取"], ["got_gold", "金の採取"], ["got_stone", "石の採取"]];
  const AGES = { tool: "道具", bronze: "青銅", iron: "鉄" }, FIRST = 4;
  const axis = { from: 0, to: 1, cursor: null, hover: null, select: null };
  let goal = "bronze", mode = "villagers", all = [], color = null, charts = [], queued = 0; const kept = {};
  const picked = () => all.filter(m => color[m.id]);
  const draw = () => { queued ||= requestAnimationFrame(() => { queued = 0; if (!$("compare").hidden) charts.forEach(c => c.draw()); }); };
  const near = (m, t) => below(m.series.t, t);
  const short = m => `${m.day} ${m.civ}`;

  // 色は選んだ時に空いている先頭を渡し、外すまで変えない
  const give = m => { const used = Object.values(color); color[m.id] = SLOTS.find(c => !used.includes(c)); };

  const ages = () => Object.entries(AGES).slice(0, goal === "iron" ? 3 : 2);

  async function open() {
    const want = goal;
    if (!kept[want]) {
      const got = await get("/api/openings/" + want).catch(e => { $("compare").replaceChildren(el("p", { textContent: "読み込めませんでした: " + e.message })); return null; });
      if (!got) return;
      kept[want] = MATCHES.map(m => {
        const o = got.find(x => x.id === m.id); if (!o) return null;
        const d = m.meta.recorded && new Date(m.meta.recorded);
        o.series.others = o.series.pop.map((v, i) => v == null || o.series.villagers[i] == null ? null : v - o.series.villagers[i]);
        for (const v of Object.values(o.at)) v.others = v.pop == null || v.villagers == null ? null : v.pop - v.villagers;
        return { ...o, name: matchName(m), civ: m.players.find(p => p.own)?.civ || "", people: m.players.length, day: d ? `${d.getMonth() + 1}/${d.getDate()} ${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}` : m.meta.file };
      }).filter(Boolean);
    }
    if (want !== goal) return;              // 読み込む間に、もう一方へ切り替えられた
    all = kept[want]; if (!color) { color = {}; all.slice(0, FIRST).forEach(give); }
    build();
  }

  function build() {
    const box = $("compare"), list = picked();
    const picks = el("div", { id: "picks" }, ...all.map(m => {
      const c = el("input", { type: "checkbox", checked: !!color[m.id], disabled: !color[m.id] && list.length >= SLOTS.length }), k = el("i", { className: "key" });
      k.style.background = color[m.id] || "transparent"; c.onchange = () => { c.checked ? give(m) : delete color[m.id]; build(); };
      return el("label", {}, c, k, m.name);
    }));
    const range = el("span", { className: "seg" }, ...[["bronze", "青銅に入るまで"], ["iron", "鉄に入るまで"]].map(([id, name]) => {
      const b = el("button", { type: "button", textContent: name, onclick: () => { goal = id; open(); } }); b.setAttribute("aria-pressed", id === goal); return b;
    }));
    const head = el("div", { className: "panel" }, el("div", { className: "bar" }, el("h2", { textContent: "並べる試合(自分の分)" }), range), picks);
    charts = [];
    if (!list.length) return box.replaceChildren(head, el("p", { className: "hint", textContent: "試合を選ぶと、ここに並びます。" }));
    axis.to = Math.max(...list.map(m => m.until)) + 10; axis.hover = null;
    box.replaceChildren(head, lines(list).root, bands(list).root, table(list)); draw();
  }

  function hover(c) {
    c.canvas.style.cursor = "default";
    c.canvas.onpointermove = e => { const t = c.t(e.clientX - c.canvas.getBoundingClientRect().left); axis.hover = Math.max(axis.from, Math.min(axis.to, t)); Tip.show(e.clientX, e.clientY, clock(axis.hover), c.read(axis.hover)); draw(); };
    c.canvas.onpointerleave = () => { axis.hover = null; Tip.hide(); draw(); };
    charts.push(c); return c;
  }

  function lines(list) {
    const c = new Chart(axis, 240, "人数と資源の動き"); c.mode = mode; c.modes(LINES, () => { mode = c.mode; draw(); });
    c.setLegend(list.map(m => ({ name: short(m), color: color[m.id], line: true })));
    c.peak = function () { return Math.max(1, ...list.flatMap(m => m.series[this.mode].map(v => v || 0))) * 1.08; };
    c.paint = function (g) {
      for (const m of list) {
        this.line(m.series.t, m.series[this.mode], color[m.id]);
        for (const [k] of ages()) {
          const t = m.marks[k], v = m.at[k]?.[this.mode]; if (t == null || v == null) continue;
          g.beginPath(); if (k === "iron") g.rect(this.x(t) - 5, this.y(v) - 5, 10, 10); else g.arc(this.x(t), this.y(v), 5, 0, 7); g.lineWidth = 2; g.strokeStyle = color[m.id]; g.fillStyle = k === "tool" ? css("--surface") : color[m.id]; g.fill(); g.stroke();
        }
      }
    };
    c.read = t => list.map(m => ({ name: short(m), color: color[m.id], value: t > m.until ? "–" : m.series[c.mode][near(m, t)] ?? "–" }));
    c.foot.textContent = `○は道具の時代、●は青銅の時代${goal === "iron" ? "、■は鉄の時代" : ""}に入った所。町の人は、担当人数に出ない分を補った値です。採取は、その時までに採った総量の推定です(残りが増えた分の合計に、使って見えなくなった分を補った値)。`;
    return hover(c);
  }

  function bands(list) {
    // 1段目が町の人と進化、2段目から下が研究など。同時に進む数だけ段を増やす
    let y = 6; const rows = list.map(m => {
      const main = [], side = [], ends = [];
      for (const s of m.spans) {
        if (["villager", "age"].includes(ICON[s.icon]?.kind)) { main.push(s); continue; }
        let r = ends.findIndex(e => e <= s.start); if (r < 0) r = ends.length; ends[r] = s.end; side.push([s, r]);
      }
      main.sort((a, b) => (ICON[a.icon].kind === "age") - (ICON[b.icon].kind === "age"));       // 重なる予約は進化を上に描く
      const top = y; y += 42 + ends.length * 16; return { m, main, side, top };
    });
    const c = new Chart(axis, y + 22, "生産と研究の並び"); c.lanes = true;
    const VILLAGER = SLOTS[0], AGE = "#8f6a1f", TECH = "#6b6b6b", UNIT = "#4d7a4a", tone = { villager: VILLAGER, age: AGE, tech: TECH };
    c.setLegend([{ name: "町の人", color: VILLAGER }, { name: "時代の進化", color: AGE }, { name: "研究", color: TECH }, { name: "ほかのユニットなど", color: UNIT }, { name: "待機(人口上限か順番待ち)", color: "#ffd84d" }]);
    c.paint = function (g) {
      const bar = (s, y, h, text) => {
        const x = this.x(s.start), w = Math.max(2, this.x(s.end) - x - 1); g.fillStyle = tone[ICON[s.icon]?.kind] || UNIT; g.beginPath(); g.roundRect(x, y, w, h, 2); g.fill();
        g.fillStyle = "#ffd84d"; for (const [a, b] of s.waiting) g.fillRect(this.x(a), y + h - 3, Math.max(1, this.x(Math.min(b, s.end)) - this.x(a)), 3);
        if (text && g.measureText(iname(s.icon)).width + 6 < w) { g.fillStyle = "#fff"; g.textBaseline = "middle"; g.fillText(iname(s.icon), x + 4, y + h / 2 + .5); }
      };
      for (const { m, main, side, top: y } of rows) {
        g.font = "11px -apple-system,'Hiragino Sans',sans-serif"; g.textAlign = "left"; g.textBaseline = "middle";
        g.fillStyle = color[m.id]; g.fillRect(this.x(0), y + 2, 10, 10); g.fillStyle = css("--text"); g.fillText(short(m), this.x(0) + 15, y + 7);
        g.fillStyle = "#262626"; g.fillRect(this.x(0), y + 16, this.x(m.until) - this.x(0), 14);
        main.forEach(s => bar(s, y + 16, 14, ICON[s.icon].kind === "age"));
        side.forEach(([s, r]) => bar(s, y + 32 + r * 16, 14, true));
      }
    };
    c.read = t => list.flatMap(m => { const on = [...new Set(m.spans.filter(s => s.start <= t && t < s.end).map(s => iname(s.icon)))]; return [{ name: short(m), color: color[m.id], value: t > m.until ? "–" : on.join("、") || "なし" }]; });
    c.foot.textContent = "各試合の1段目が町の人の生産と時代の進化で、暗い所は何も作っていない時間。下の段が研究など。";
    return hover(c);
  }

  function table(list) {
    const num = v => v == null ? "–" : String(v), time = v => v == null ? "–" : clock(v), place = (r, t) => r ? `${r[0]}番目 / ${r[1]}人${r[2] ? `(ほか${r[2]}人は読めず)` : ""}` : t == null ? "–" : "スコア欄で読めず";
    const rows = [], sec = t => rows.push([t]), row = (name, f) => rows.push([name, ...list.map(f)]);
    sec("時代の進化");
    for (const [k, age] of ages()) { row(`${age}の研究を始めた`, m => time(m.marks[k + "_start"])); row(`${age}の時代に入った`, m => m.marks[k] == null ? "入っていない" : time(m.marks[k])); row("　全員の中で", m => place(m.rank[k], m.marks[k])); }
    const moments = ages().flatMap(([k, age]) => [[k + "_start", `${age}の研究を始めたとき`], [k, `${age}の時代に入ったとき`]]);
    sec("そのときの町の人 / 総人口");
    for (const [k, name] of moments) row(name, m => m.at[k] ? `${num(m.at[k].villagers)} / ${num(m.at[k].pop)}` : "–");
    sec("そのときの担当(食料・木・金・石)");
    for (const [k, name] of moments) if (k !== "tool") row(name, m => m.at[k] ? ["w_food", "w_wood", "w_gold", "w_stone"].map(w => num(m.at[k][w])).join("・") : "–");
    sec("そのときまでに採った量の推定(食料・木・金・石)");
    for (const [k, name] of moments) row(name, m => m.at[k] ? ["food", "wood", "gold", "stone"].map(r => num(m.at[k]["got_" + r])).join("・") : "–");
    sec("町の人も進化も作っていない時間");
    ages().forEach(([k, age], n) => row(`${n ? ages()[n - 1][1] + "に入ってから" : "開始から"}${age}の研究まで`, m => time(m.idle[k])));
    sec("人口が家の上限に達していた時間"); row("合計", m => time(m.capped));
    sec(`${AGES[goal]}までに終えた研究`);
    const techs = m => m.done.filter(e => ICON[e.icon]?.kind === "tech"), names = [...new Set(list.flatMap(m => techs(m)).sort((a, b) => a.t - b.t).map(e => iname(e.icon)))];
    names.forEach(n => row(n, m => time(techs(m).find(e => iname(e.icon) === n)?.t)));
    if (!names.length) row("なし", () => "–");
    sec(`${AGES[goal]}までに作った数`);
    const made = m => { const c = {}; m.done.filter(e => isUnit(e.icon)).forEach(e => c[iname(e.icon)] = (c[iname(e.icon)] || 0) + e.n); return c; };
    [...new Set(list.flatMap(m => Object.keys(made(m))))].forEach(n => row(n, m => num(made(m)[n] ?? 0)));
    const title = m => { const k = el("i", { className: "key" }); k.style.background = color[m.id]; return el("th", {}, k, `${short(m)}\n${m.people}人戦`); };
    return el("div", { className: "panel" }, el("div", { className: "bar" }, el("h2", { textContent: "数字で比べる" })), el("div", { className: "wrap" }, el("table", { className: "data" }, el("tr", {}, el("th"), ...list.map(title)),
      ...rows.map(r => r.length === 1 ? el("tr", { className: "head" }, el("td", { colSpan: list.length + 1, textContent: r[0] })) : el("tr", {}, ...r.map(v => el("td", { textContent: v })))))));
  }
  addEventListener("resize", draw);
  return { open };
})();
