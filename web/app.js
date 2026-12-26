"use strict";
const $ = id => document.getElementById(id);
const SLOTS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const WORK = [["w_food", "食料", "--food"], ["w_wood", "木", "--wood"], ["w_gold", "金", "--gold"], ["w_stone", "石", "--stone"], ["idle", "待機", "--idle"]];
const KINDS = { all: "すべて", age: "時代・研究", loss: "人口減", contact: "接触", make: "生産", note: "メモ" };
const GROUP = { age: "age", tech: "age", gone: "age", loss: "loss", contact: "contact", cap: "make", gap: "make", note: "note" };
let D, MATCHES = [], RECORDING = false, ICON = {}, NOTES = [], charts = [], filter = "all", looping = false;
const axis = { from: 0, to: 1, cursor: 0, hover: null, select: null };
const video = $("video");

// ---- 時刻の変換: コマ番号・動画の秒・ゲーム内の秒 ----
// ミニマップの動画は録画と同じ長さ・同じ時刻なので、どちらを出していても同じ式で変換できる
const below = (a, v) => { let lo = 0, hi = a.length - 1; while (lo < hi) { const m = (lo + hi + 1) >> 1; a[m] <= v ? lo = m : hi = m - 1; } return lo; };
const at = g => below(D.game, g);
const toVideo = g => { const i = at(g), a = D.game[i], b = D.game[i + 1] ?? a; return D.meta.first_video + (i + (b > a ? Math.min(1, Math.max(0, (g - a) / (b - a))) : 0)) / D.meta.sample_fps; };
const toGame = v => { const x = Math.max(0, Math.min(D.game.length - 1, (v - D.meta.first_video) * D.meta.sample_fps)), i = Math.floor(x); return D.game[i] + ((D.game[i + 1] ?? D.game[i]) - D.game[i]) * (x - i); };
const pcolor = id => css("--p" + id);
const player = id => D.players.find(p => p.id === id);
const iname = k => ICON[k]?.name ?? "不明";
const isUnit = k => ["unit", "villager"].includes(ICON[k]?.kind);
const get = async u => { const r = await fetch(u); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status); return r.json(); };
const post = (u, v) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(v) }).then(async r => { if (!r.ok) throw new Error((await r.json()).error); return r.json(); });
// 人口グラフの値。自分は HUD の実測、ほかは10秒ごとの点の間を直線で結ぶ
const popAt = (p, g) => {
  if (p.own) return D.series.pop[at(g)];
  const t = D.graph.t, v = D.graph.pop[p.id], i = below(t, g), a = v[i], b = v[i + 1] ?? a;
  return a == null || b == null ? a : a + (b - a) * Math.min(1, (g - t[i]) / ((t[i + 1] ?? t[i] + 1) - t[i]));
};
const say = t => { $("message").textContent = t; $("message").hidden = !t; };

const matchName = m => `${m.meta.recorded ? new Date(m.meta.recorded).toLocaleString("ja-JP", { dateStyle: "medium", timeStyle: "short" }) : m.meta.file}  ${m.players.find(p => p.own)?.civ || ""}  ${clock(m.meta.game_end)}`;

async function start() {
  const list = MATCHES = await get("/api/matches");
  if (!list.length) return say("解析済みの試合がありません。\nこのフォルダに録画(mp4)を置いて「振り返りを開く.command」を実行してください。");
  $("match").replaceChildren(...list.map(m => el("option", { value: m.id, textContent: matchName(m) })));
  const want = location.hash.slice(1); if (list.some(m => m.id === want)) $("match").value = want;
  $("match").onchange = () => { location.hash = $("match").value; load($("match").value); };
  document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => tab(b.dataset.tab));
  await load($("match").value);
}

let shown = "review";
function tab(name) {
  shown = name;
  for (const n of ["review", "setup", "post", "table", "icons", "compare"]) $(n).hidden = n !== name;
  document.querySelectorAll("#tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  if (name !== "review") video.pause(); else redraw();
  $("teams").hidden = name === "compare"; if (name === "compare") Compare.open();
}

async function load(id) {
  say("読み込んでいます…"); const before = shown;
  video.pause();
  const [d, icons, notes] = await Promise.all([get(`/match/${id}/data.json`), get("/api/icons"), get(`/match/${id}/notes`)]);
  if (d.version !== 2) return say(`この試合は古い形の解析結果です。録画があれば、このフォルダに置いて「振り返りを開く.command」をもう一度実行してください。録画が無ければ、python3 -m aoe_review.analyze ${id} --reuse で計算をやり直してください。`);
  D = d; NOTES = notes; ICON = Object.fromEntries(icons.map(i => [i.key, i]));
  Object.assign(axis, { from: 0, to: D.meta.game_end, cursor: D.game[0], hover: null, select: null });
  RECORDING = MATCHES.find(m => m.id === id)?.recording; $("source").hidden = !RECORDING; source("map");
  teams(); buildCharts(); filters(); events(); setup(); postgame(); table(); icons_(); selection();
  say(""); tab(shown === before ? "review" : shown); setTime(D.game[0], false);
}

// チームの印。同じチームは同じ形で、色は各プレイヤーの色。0〜1の正方形の中の頂点で、空は丸
const SHAPES = [[], [[.5, 0], [1, .95], [0, .95]], [[.06, .06], [.94, .06], [.94, .94], [.06, .94]], [[.5, 0], [1, .5], [.5, 1], [0, .5]],
  [[.35, 0], [.65, 0], [.65, .35], [1, .35], [1, .65], [.65, .65], [.65, 1], [.35, 1], [.35, .65], [0, .65], [0, .35], [.35, .35]], [[0, .05], [1, .05], [.5, 1]],
  [[.25, .05], [.75, .05], [1, .5], [.75, .95], [.25, .95], [0, .5]], [[0, 0], [.5, .3], [1, 0], [1, 1], [.5, .7], [0, 1]]];
const sides = () => [...new Set([player(D.meta.own).team, ...D.players.map(p => p.team)])];          // 自分のチームが先頭
const shape = p => SHAPES[sides().indexOf(p.team) % SHAPES.length];
function mark(p) {
  const k = el("i", { className: "key mark" }), s = shape(p); k.style.background = pcolor(p.id);
  k.style.clipPath = s.length ? `polygon(${s.map(([x, y]) => `${x * 100}% ${y * 100}%`).join()})` : "circle(50%)"; return k;
}
function teams() {
  const by = {}; D.players.forEach(p => (by[p.team] ??= []).push(p));
  $("teams").replaceChildren(...Object.values(by).sort((a, b) => b.some(p => p.own) - a.some(p => p.own)).map(t => el("div", { className: "team" }, ...t.map(p => {
    return el("span", { className: "who" }, mark(p), `${p.name}${p.civ ? `(${p.civ})` : ""}`);
  }))));
}

// ---- 動画。ふだんはミニマップだけの動画、元の録画が残っていれば切り替えられる ----
function source(kind) {
  const map = kind === "map";
  video.pause(); video.className = map ? "map" : ""; video.controls = !map;
  video.onerror = () => { $("videosize").textContent = map ? "動画を読めません" : "録画を読めません(移動か削除をした可能性があります)"; };
  video.onloadedmetadata = () => { video.currentTime = toVideo(axis.cursor); video.playbackRate = +$("speed").value; };
  video.src = map ? `/match/${D.id}/map.mp4` : `/match/${D.id}/video`;
  $("videotitle").textContent = map ? "ミニマップの動画" : "元の録画";
  $("videosize").textContent = map ? mb(D.minimap.bytes) : ""; $("marks").hidden = !map; $("sound").hidden = map && !D.minimap.audio; redraw();
  document.querySelectorAll("#source button").forEach(b => b.setAttribute("aria-pressed", b.dataset.src === kind));
}
const mb = n => `${Math.round(n / 1e6)} MB`;
document.querySelectorAll("#source button").forEach(b => b.onclick = () => source(b.dataset.src));
const toggle = () => { if (!video.paused) return video.pause(); video.play().catch(() => {}); };
$("play").onclick = toggle;
video.onplay = video.onpause = () => { $("play").textContent = video.paused ? "▶ 再生" : "■ 停止"; };
$("speed").onchange = () => { video.playbackRate = +$("speed").value; };
// 音量は次に開いたときも同じにする
const saved = localStorage.getItem("volume"); video.volume = saved == null ? .5 : Math.min(1, Math.max(0, +saved || 0));
const volume = () => { $("volume").value = video.muted ? 0 : Math.round(video.volume * 100); };
$("volume").oninput = () => { video.muted = false; video.volume = $("volume").value / 100; };
video.onvolumechange = () => { volume(); localStorage.setItem("volume", video.volume); }; volume();
// 読み取りの1コマ(録画の0.5秒)ずつ動かす。一時停止中は同じ時刻が続くので、時刻が変わる所まで飛ぶ
function frameStep(d) { video.pause(); let i = at(axis.cursor); const g = D.game[i]; do i += d; while (D.game[i] === g); if (i >= 0 && i < D.game.length) setTime(D.game[i]); }
document.querySelectorAll("#transport [data-step]").forEach(b => b.onclick = () => setTime(axis.cursor + +b.dataset.step));
document.querySelectorAll("#transport [data-frame]").forEach(b => b.onclick = () => frameStep(+b.dataset.frame));

// ---- 現在位置 ----
function setTime(g, seek = true) {
  axis.cursor = Math.max(D.game[0], Math.min(D.meta.game_end, g));
  if (seek) video.currentTime = toVideo(axis.cursor);
  now(); redraw(); markEvent();
}
function now() {
  const i = at(axis.cursor), s = D.series, v = k => s[k][i] ?? "–";
  const item = (n, t) => el("span", {}, n + " ", el("b", { textContent: t }));
  $("now").replaceChildren(item("ゲーム内", clock(axis.cursor)), item("人口", `${v("pop")}/${v("cap")}`), item("食料", v("food")), item("木", v("wood")), item("金", v("gold")), item("石", v("stone")),
    item("担当", WORK.map(([k, n]) => `${n}${v(k)}`).join(" ")));
}
let frame = 0;
const redraw = () => { frame ||= requestAnimationFrame(() => { frame = 0; if (!D || $("review").hidden) return; charts.forEach(c => c.draw()); drawMap(); }); };
(function follow() {
  requestAnimationFrame(follow);
  if (!D || video.paused || video.seeking) return;
  if (looping && axis.select && toGame(video.currentTime) >= axis.select[1]) { video.currentTime = toVideo(axis.select[0]); return; }
  const g = toGame(video.currentTime);
  if (Math.abs(g - axis.cursor) > .15) setTime(g, false);
})();
// 止まったあとに、表示を動画の止まった位置へ合わせる(速い再生では、止める間にも数秒進む)
const settle = () => { if (!D || !video.paused || video.seeking) return; const g = toGame(video.currentTime); if (Math.abs(g - axis.cursor) > 1) setTime(g, false); };
video.addEventListener("seeked", settle); video.addEventListener("pause", settle);

// ---- グラフ ----
function buildCharts() {
  const S = D.series, P = D.people, T = D.game, n = T.length;
  charts = [];
  const add = (h, title) => { const c = new Chart(axis, h, title); charts.push(c); return c; };
  const other = S.pop.map((v, i) => v == null || P.fixed[i] == null ? null : v - P.fixed[i]);
  const blue = SLOTS[0], orange = SLOTS[1], sub = css("--sub");

  let c = add(170, "自分の人口");
  const pl = [["総人口", S.pop, "#efefef"], ["町の人(表示の合計)", P.shown, blue], ["町の人(補正後)", P.fixed, blue, [5, 4]], ["その他の人口(軍など)", other, orange]];
  c.setLegend([...pl.map(([name, , color, dash]) => ({ name, color, dash, line: true })), { name: "家の上限", color: sub, dash: true, line: true }]);
  c.peak = () => Math.max(...S.pop.map(v => v || 0)) * 1.08;
  c.paint = function () { this.line(T, S.cap, sub, { dash: [6, 4], width: 1.5 }); this.line(T, P.fixed, blue, { dash: [5, 4] }); for (const [, v, col, dash] of pl) if (!dash) this.line(T, v, col); };
  c.read = i => [...pl.map(([name, v, color]) => ({ name, color, value: v[i] ?? "–" })), { name: "家の上限", color: sub, value: S.cap[i] ?? "–" }];
  c.foot.textContent = "補正後 = 建設・修理・移動中などで担当人数に出ない町の人を、あとで表示に戻った人数の範囲で補った値。その他 = 総人口 − 補正後の町の人(船や交易の人も含む)。";

  c = add(150, "町の人の割り当て"); c.mode = "count";
  const sum = Array.from({ length: n }, (_, i) => WORK.reduce((a, [k]) => a == null || S[k][i] == null ? null : a + S[k][i], 0));
  const stack = {}; for (const m of ["count", "ratio"]) { let base = sum.map(v => v == null ? null : 0); stack[m] = WORK.map(([k]) => { const lo = base; base = lo.map((v, i) => v == null ? null : v + (m === "ratio" ? (sum[i] ? S[k][i] / sum[i] * 100 : 0) : S[k][i])); return [lo, base]; }); }
  c.modes([["count", "人数"], ["ratio", "割合"]], redraw);
  c.setLegend(WORK.map(([, name, v]) => ({ name, color: css(v) })));
  c.peak = function () { return this.mode === "ratio" ? 100 : Math.max(...sum.map(v => v || 0)); };
  c.paint = function (g) { stack[this.mode].forEach(([lo, hi], j) => { this.area(T, lo, hi, css(WORK[j][2]), .85); this.line(T, hi, css("--surface"), { width: 1.5 }); }); };
  c.read = i => WORK.map(([k, name, v]) => ({ name: name + (sum[i] ? ` ${Math.round(S[k][i] / sum[i] * 100)}%` : ""), color: css(v), value: S[k][i] ?? "–" }));

  production(add(170, "生産"));

  c = add(190, "各プレイヤー"); c.mode = D.graph ? "pop" : "score";
  const view = { pop: D.graph && [D.graph.t, D.graph.pop], score: [T, Object.fromEntries(D.players.map(p => [p.id, D.board[p.id].score]))], team: [T, Object.fromEntries(D.players.map(p => [p.id, D.board[p.id].team]))] };
  c.modes([...(D.graph ? [["pop", "人口"]] : []), ["score", "スコア"]], () => { note(); redraw(); });
  const note = () => c.foot.textContent = c.mode === "pop" ? "試合後の人口グラフの割合を、自分の人口(HUD)で人数に直した値です。作成時に試した1試合では、グラフの目盛りから読んだ総人口との差は最大4%でした。" : "画面右下のスコア欄の個人点。";
  note(); c.setLegend(D.players.map(p => ({ name: p.name, color: pcolor(p.id), line: true })));
  c.peak = function () { return Math.max(...D.players.flatMap(p => view[this.mode][1][p.id].map(v => v || 0))); };
  c.paint = function () { const [t, v] = view[this.mode]; for (const p of [...D.players].sort((a, b) => a.own - b.own)) this.line(t, v[p.id], pcolor(p.id), { width: p.own ? 3 : 2 }); };
  c.read = function (i, g) { const [t, v] = view[this.mode]; return D.players.map(p => { const x = this.mode === "pop" ? popAt(p, g) : v[p.id][below(t, g)]; return { name: p.name, color: pcolor(p.id), value: x == null ? "–" : Math.round(x) }; }).sort((a, b) => b.value - a.value); };

  c = add(150, "資源の保有量");
  const res = [["food", "食料", "--food"], ["wood", "木", "--wood"], ["gold", "金", "--gold"], ["stone", "石", "--stone"]];
  c.setLegend(res.map(([, name, v]) => ({ name, color: css(v), line: true })));
  c.peak = () => Math.max(...res.flatMap(([k]) => S[k].map(v => v || 0)));
  c.paint = function () { for (const [k, , v] of res) this.line(T, S[k], css(v)); };
  c.read = i => res.map(([k, name, v]) => ({ name, color: css(v), value: S[k][i] ?? "–" }));
  c.foot.textContent = "使わずに残っている量です。採集量ではありません(増減には消費も含まれます)。";

  $("charts").replaceChildren(...charts.map(c => c.root)); charts.forEach(pointer);
}

function production(c) {
  const done = D.production.events.filter(e => e.kind === "done" && isUnit(e.icon));
  const total = {}; done.forEach(e => total[e.icon] = (total[e.icon] || 0) + 1);
  // 色は種類に固定する。町の人を先頭に、多い順で7種まで。残りは「その他」
  const order = Object.keys(total).sort((a, b) => (ICON[b].kind === "villager") - (ICON[a].kind === "villager") || total[b] - total[a]);
  const color = {}; order.forEach((k, i) => color[k] = i < 7 ? SLOTS[i] : "#8a8a8a");
  const named = order.slice(0, 7), rest = order.slice(7);
  const rows = [...named.map(k => [iname(k), color[k], [k]]), ...(rest.length ? [["その他", "#8a8a8a", rest]] : [])];
  const count = (ks, a, b) => done.filter(e => ks.includes(e.icon) && e.t >= a && e.t < b).length;
  const lanes = []; const spans = D.production.spans.map(s => { let r = lanes.findIndex(e => e <= s.start); if (r < 0) r = lanes.length; lanes[r] = s.end; return { ...s, row: r }; });
  const waited = spans.reduce((a, s) => a + s.waiting.reduce((x, [p, q]) => x + q - p, 0), 0);
  const bins = Array.from({ length: Math.ceil(D.meta.game_end / 60) }, (_, m) => rows.map(r => count(r[2], m * 60, m * 60 + 60)));
  const cum = rows.map(r => { let v = 0; const ts = [0], vs = [0]; for (const e of done) if (r[2].includes(e.icon)) { ts.push(e.t, e.t); vs.push(v, ++v); } ts.push(D.meta.game_end); vs.push(v); return [ts, vs]; });
  c.mode = "minute";
  const legend = () => c.setLegend([...rows.map(([name, col], j) => ({ name: `${name} ${rows[j][2].reduce((a, k) => a + total[k], 0)}`, color: col, line: c.mode === "total" })),
    ...(c.mode === "lane" ? [{ name: "研究・進化", color: "#6b6b6b" }, { name: "待機(人口上限か順番待ち)", color: "#ffd84d" }] : [])]);
  const change = () => {
    c.lanes = c.mode === "lane"; c.height = c.lanes ? Math.max(90, lanes.length * 20 + 30) : 170; legend(); redraw();
    c.foot.textContent = c.lanes ? `左上の生産欄に出ていた施設ごとの枠。生産・研究が待たされた時間は合わせて ${clock(waited)}(複数の施設の合計)。` : "左上の生産欄の進み具合から数えた完成数。取り消した予約は含みません。";
  };
  c.modes([["minute", "毎分"], ["total", "累計"], ["lane", "施設ごと"]], change); change();
  c.peak = function () { return this.mode === "minute" ? Math.max(...bins.map(b => b.reduce((x, y) => x + y, 0))) : Math.max(...cum.map(([, v]) => v[v.length - 1]), 1); };
  c.paint = function (g) {
    if (this.mode === "total") return cum.forEach(([t, v], j) => this.line(t, v, rows[j][1]));
    if (this.mode === "lane") {
      for (const s of spans) {
        const x = this.x(s.start), w = Math.max(2, this.x(s.end) - x - 2), y = 8 + s.row * 20;
        if (x > this.w || x + w < 0) continue;
        g.fillStyle = isUnit(s.icon) ? color[s.icon] || "#8a8a8a" : "#6b6b6b"; g.beginPath(); g.roundRect(x, y, w, 16, 3); g.fill();
        g.fillStyle = "#ffd84d"; for (const [a, b] of s.waiting) g.fillRect(this.x(a), y + 12, Math.max(1, this.x(b) - this.x(a)), 4);
        const label = iname(s.icon); g.font = "11px -apple-system,'Hiragino Sans',sans-serif"; g.textAlign = "left"; g.textBaseline = "middle";
        if (g.measureText(label).width + 10 < w) { g.fillStyle = "#fff"; g.fillText(label, x + 5, y + (s.waiting.length ? 6 : 8.5)); }
      }
      return;
    }
    bins.forEach((b, m) => {
      const x0 = this.x(m * 60), full = this.x(m * 60 + 60) - x0, w = Math.max(1, Math.min(24, full - 2)), x = x0 + (full - w) / 2; let base = 0;
      const top = b.reduce((k, v, j) => v ? j : k, -1);
      b.forEach((v, j) => { if (!v) return; const y1 = this.y(base + v), y0 = this.y(base) - (base ? 2 : 0); g.fillStyle = rows[j][1]; g.beginPath(); g.roundRect(x, y1, w, Math.max(1, y0 - y1), j === top ? [Math.min(4, w / 2), Math.min(4, w / 2), 0, 0] : 0); g.fill(); base += v; });
    });
  };
  c.read = function (i, g) {
    if (this.mode === "lane") return spans.filter(s => s.start <= g && g < s.end).map(s => ({ name: iname(s.icon) + (s.waiting.some(([a, b]) => a <= g && g < b) ? "(待機中)" : ""), color: isUnit(s.icon) ? color[s.icon] : "#6b6b6b", value: "" }));
    const m = Math.min(bins.length - 1, Math.floor(g / 60));
    return rows.map(([name, col], j) => ({ name, color: col, value: this.mode === "minute" ? bins[m][j] : cum[j][1][below(cum[j][0], g)] }));
  };
  c.head = g => c.mode === "minute" ? `${clock(Math.floor(g / 60) * 60)} からの1分` : clock(g);
}

function pointer(c) {
  let down = null;
  const where = e => { const r = c.canvas.getBoundingClientRect(); return Math.max(axis.from, Math.min(axis.to, c.t(e.clientX - r.left))); };
  c.canvas.onpointerdown = e => { if (e.button) return; down = { x: e.clientX, t: where(e), moved: false }; c.canvas.setPointerCapture(e.pointerId); };
  c.canvas.onpointermove = e => {
    const g = where(e); axis.hover = g;
    if (down && (down.moved ||= Math.abs(e.clientX - down.x) > 5)) axis.select = [Math.min(down.t, g), Math.max(down.t, g)];
    Tip.show(e.clientX, e.clientY, c.head ? c.head(g) : clock(g), c.read(at(g), g)); redraw();
  };
  c.canvas.onpointerup = e => { if (!down) return; const d = down; down = null; if (d.moved) selection(); else setTime(d.t); };
  c.canvas.onpointercancel = () => { down = null; };
  c.canvas.onpointerleave = () => { axis.hover = null; Tip.hide(); redraw(); };
}

// ---- 選んだ区間 ----
function selection() {
  const s = axis.select, on = !!s; if (!on) looping = false;
  for (const b of ["zoom", "loop", "clear"]) $(b).hidden = !on;
  $("unzoom").hidden = axis.from === 0 && axis.to === D.meta.game_end;
  $("loop").setAttribute("aria-pressed", looping);
  $("rangeinfo").textContent = on ? `選択中 ${clock(s[0])}〜${clock(s[1])}(${clock(s[1] - s[0])})` : "グラフをなぞると値、クリックでその場面へ、ドラッグで区間を選べます。";
  $("summary").hidden = !on; if (on) summary(...s); redraw();
}
function summary(a, b) {
  const S = D.series, i = at(a), j = at(b), box = (title, rows) => el("div", {}, el("h2", { textContent: title }), rows.length ? el("table", {}, ...rows.map(([n, v]) => el("tr", {}, el("td", { textContent: n }), el("td", { textContent: v })))) : el("span", { textContent: "なし" }));
  const diff = (x, y) => x == null || y == null ? "–" : `${Math.round(x)} → ${Math.round(y)}(${y - x >= 0 ? "+" : "−"}${Math.abs(Math.round(y - x))})`;
  const inside = D.production.events.filter(e => e.t >= a && e.t < b), made = {}; inside.filter(e => e.kind === "done").forEach(e => made[e.icon] = (made[e.icon] || 0) + 1);
  let lost = 0; for (let k = i + 1; k <= j; k++) if (S.pop[k] != null && S.pop[k - 1] != null) lost += Math.max(0, S.pop[k - 1] - S.pop[k]);
  const overlap = (p, q) => Math.max(0, Math.min(q, b) - Math.max(p, a)), wait = D.production.spans.reduce((s, x) => s + x.waiting.reduce((u, [p, q]) => u + overlap(p, q), 0), 0);
  const mean = k => { let s = 0, n = 0; for (let x = i; x <= j; x++) if (S[k][x] != null) { s += S[k][x]; n++; } return n ? (s / n).toFixed(1) : "–"; };
  const seen = D.events.filter(e => e.kind === "contact" && (e.end ?? e.t) >= a && e.t <= b);
  $("summary").replaceChildren(
    box("完成したもの", Object.entries(made).sort((x, y) => y[1] - x[1]).map(([k, v]) => [iname(k), isUnit(k) ? `${v}体` : "研究"])),
    box("自分", [["総人口", diff(S.pop[i], S.pop[j])], ["町の人(補正後)", diff(D.people.fixed[i], D.people.fixed[j])], ["減った人口の合計", lost], ["生産の待機(施設の合計)", clock(wait)]]),
    box("平均の割り当て", WORK.map(([k, n]) => [n, mean(k)])),
    D.graph ? box("各プレイヤーの人口", D.players.map(p => [p.name, diff(popAt(p, a), popAt(p, b))])) : box("スコア", D.players.map(p => [p.name, diff(D.board[p.id].score[i], D.board[p.id].score[j])])),
    box("地図で見えた接触", seen.sort((x, y) => y.amount - x.amount).slice(0, 6).map(e => [e.text, clock(e.t)])));
}
$("zoom").onclick = () => { [axis.from, axis.to] = axis.select; if (axis.to - axis.from < 20) axis.to = axis.from + 20; axis.select = null; selection(); };
$("unzoom").onclick = () => { axis.from = 0; axis.to = D.meta.game_end; selection(); };
$("clear").onclick = () => { axis.select = null; selection(); };
$("loop").onclick = () => { looping = !looping; $("loop").setAttribute("aria-pressed", looping); if (looping) { setTime(axis.select[0]); video.play(); } };

// ---- 年表とメモ ----
function filters() {
  $("filters").replaceChildren(...Object.entries(KINDS).map(([k, name]) => { const b = el("button", { textContent: name, type: "button" }); b.setAttribute("aria-pressed", k === filter); b.onclick = () => { filter = k; filters(); events(); }; return b; }));
}
function events() {
  const all = [...D.events, ...NOTES.map((n, i) => ({ t: n.t, kind: "note", text: n.text, note: i }))].sort((a, b) => a.t - b.t).filter(e => filter === "all" ? !e.minor : GROUP[e.kind] === filter);
  $("events").replaceChildren(...all.map(e => {
    const k = el("i", { className: "key" }); k.style.background = e.kind === "note" ? "#efefef" : e.player ? pcolor(e.player) : e.players ? `linear-gradient(90deg,${pcolor(e.players[0])} 50%,${pcolor(e.players.find(p => player(p).team !== player(e.players[0]).team))} 50%)` : "#777";
    const text = e.kind === "tech" ? iname(e.icon) + (ICON[e.icon]?.kind === "building" ? "が完成した" : "の研究が完了した") : e.kind === "note" ? `メモ: ${e.text}` : e.text;
    const b = el("button", { type: "button" }, el("time", { textContent: clock(e.t) }), k, el("span", { textContent: text })); b.onclick = () => { setTime(e.t - (e.kind === "note" ? 0 : 3)); focus = e.x != null ? { ...e, until: performance.now() + 2500 } : null; };
    const li = el("li", { className: e.kind === "note" ? "note" : "" }, b); li.dataset.t = e.t;
    if (e.kind === "note") { const x = el("button", { className: "del", type: "button", textContent: "×", title: "メモを消す" }); x.onclick = () => saveNotes(NOTES.filter((_, i) => i !== e.note)); li.append(x); }
    return li;
  }));
  if (!all.length) $("events").replaceChildren(el("li", { className: "hint", textContent: "該当する出来事はありません。" }));
  markEvent(true);
}
let current = null;
function markEvent(force) {
  let hit = null; for (const li of $("events").children) if (+li.dataset.t <= axis.cursor + 3.5) hit = li;
  if (hit === current && !force) return; current?.classList.remove("current"); current = hit; if (!hit) return; hit.classList.add("current");
  const box = $("events"); if (!box.matches(":hover")) box.scrollTop = hit.offsetTop - box.offsetTop - box.clientHeight / 2;
}
const saveNotes = async n => { try { NOTES = await post(`/match/${D.id}/notes`, n); events(); return true; } catch (e) { alert("メモを保存できませんでした: " + e.message); return false; } };
$("noteform").onsubmit = async e => { e.preventDefault(); const t = $("notetext").value.trim(); if (t && await saveNotes([...NOTES, { t: Math.round(axis.cursor), text: t }])) $("notetext").value = ""; };

// ---- ミニマップの動画に重ねる丸 ----
let focus = null;
const ground = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
// まだ探索していない拠点。名前を書く所に地形が見え始めたら消す(地形や点の邪魔をしないため)
function hiddenHomes() {
  const lab = D.minimap.label;
  if (!lab || video.readyState < 2 || video.currentTime < D.meta.first_video || axis.cursor >= D.meta.game_end) return [];
  const [w, h] = D.minimap.size, c = ground.canvas, [rx, ry] = lab.half, [top, right, bottom] = D.minimap.corners; if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  ground.drawImage(video, 0, 0, w, h);
  const cy = (top[1] + bottom[1]) / 2, inside = (x, y) => Math.abs(x - top[0]) / (right[0] - top[0]) + Math.abs(y - cy) / (bottom[1] - cy) < .95;
  return D.players.filter(p => {
    if (!p.home) return false;
    const x0 = Math.round(p.home[0]) - rx, y0 = Math.round(p.home[1]) - ry, W = 2 * rx + 1, px = ground.getImageData(x0, y0, W, 2 * ry + 1).data; let all = 0, seen = 0;
    for (let i = 0; i < px.length; i += 4) { const n = i / 4; if (!inside(x0 + n % W, y0 + Math.floor(n / W))) continue; all++; seen += Math.max(px[i], px[i + 1], px[i + 2]) >= lab.black; }
    return seen < all * lab.explored;
  });
}
function drawMap() {
  const cv = $("overlay"), g = cv.getContext("2d"), z = cv.width / D.minimap.size[0], map = video.classList.contains("map");
  g.clearRect(0, 0, cv.width, cv.height);
  const live = D.events.filter(e => e.kind === "contact" && e.t <= axis.cursor + 1 && (e.end ?? e.t) >= axis.cursor - 1);
  if (focus && performance.now() > focus.until) focus = null;
  if (map && $("circles").checked) for (const e of focus && !live.includes(focus) ? [...live, focus] : live) { g.strokeStyle = "#fff"; g.lineWidth = focus && e.t === focus.t && e.x === focus.x ? 5 : 2; g.beginPath(); g.arc(e.x * z, e.y * z, 26, 0, 7); g.stroke(); }
  if (map && $("civs").checked) {
    g.save(); g.font = "600 13px sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.globalAlpha = .8; g.lineWidth = 3; g.strokeStyle = "#000";
    for (const p of hiddenHomes()) { const x = p.home[0] * z, y = p.home[1] * z, name = p.civ || p.name; g.fillStyle = pcolor(p.id); g.beginPath(); const s = shape(p), r = 7; if (s.length) { s.forEach(([u, v]) => g.lineTo(x + (u * 2 - 1) * r, y - 12 + (v * 2 - 1) * r)); g.closePath(); } else g.arc(x, y - 12, r, 0, 7); g.stroke(); g.fill(); g.strokeText(name, x, y + 5); g.fillText(name, x, y + 5); }
    g.restore();
  }
  $("mapnote").textContent = !map ? "録画を消すと、この表示は選べなくなります。ほかはそのまま使えます。" : live.length ? "接触: " + live.slice(0, 3).map(e => e.text).join(" / ") : "色の点は当時見えていた物だけです。視界の外に出ると消えます(消えても倒れたとは限りません)。";
}
$("circles").onchange = $("civs").onchange = redraw;

// ---- ほかのタブ ----
function setup() {
  const ages = ["", "石の時代", "道具の時代", "青銅の時代", "鉄の時代"];
  const age = ages[D.board[D.meta.own].age.find(v => v)] || "–", order = sides();
  const rows = r => el("table", { className: "data" }, ...r.map(([a, b]) => el("tr", {}, el("td", { textContent: a }), el("td", { textContent: b ?? "(読めませんでした)" }))));
  const people = el("table", { className: "data" }, el("tr", {}, ...["プレイヤー", "文明", "チーム"].map(t => el("th", { textContent: t }))), ...D.players.map(p => {
    return el("tr", {}, el("td", {}, el("span", { className: "who" }, mark(p), p.name)), el("td", { textContent: p.civ || "–" }), el("td", { textContent: order.indexOf(p.team) + 1 }));
  }));
  const actual = el("div", { className: "wrap" }, el("h2", { textContent: D.game[0] < 5 ? "試合が始まったときの実際の値" : `録画の始まり(${clock(D.game[0])})の値` }), rows([["食料", D.start.food], ["木", D.start.wood], ["金", D.start.gold], ["石", D.start.stone], ["人口 / 家の上限", D.start.pop?.replace("/", " / ")], ["自分の時代", age]]), el("h2", { textContent: "参加者" }), people,
    el("p", { className: "foot", textContent: "試合中の画面から読んだ値です。「標準設定」や「ランダム」の実際の中身が分かります。チームはスコアの動きから分けたもので、番号は設定画面と違うことがあります。" }));
  $("setup").replaceChildren(...D.setup.map(s => el("section", { className: "shot" }, el("img", { src: `/match/${D.id}/${s.file}`, alt: `試合前の${s.tab}の画面` }),
    el("div", { className: "wrap" }, el("h2", { textContent: s.tab }), rows(s.fields), el("p", { className: "foot", textContent: "文字認識による読み取りです。誤りがあれば左の画像が正です。" })))),
    ...(D.setup.length ? [] : [el("p", { textContent: "この録画には試合前の設定画面が映っていません。録画を設定画面から始めると、次からここに残ります。" })]), el("section", { className: "shot one" }, actual));
}
function postgame() {
  const names = r => player(r)?.name ?? r;
  $("post").replaceChildren(...(D.post.length ? D.post.map(s => {
    const right = el("div", { className: "wrap" }, el("h2", { textContent: s.title || "画面" }));
    if (s.table) right.append(el("table", { className: "data" }, el("tr", {}, el("th", { textContent: "プレイヤー" }), ...s.table.columns.map(c => el("th", { textContent: c }))), ...Object.entries(s.table.rows).map(([p, v]) => el("tr", {}, el("td", { textContent: names(p) }), ...v.map(x => el("td", { textContent: x ?? "" }))))), el("p", { className: "foot", textContent: "文字認識による読み取りです。空欄や誤りがあれば左の画像が正です。" }));
    return el("section", { className: "shot" }, el("img", { src: `/match/${D.id}/${s.file}`, alt: s.title || "試合後の画面", loading: "lazy" }), right);
  }) : [el("p", { textContent: "この録画には試合後の統計画面が映っていません。" })]));
}
function minuteRows() {
  const S = D.series, units = [...new Set(D.production.events.filter(e => e.kind === "done" && isUnit(e.icon)).map(e => e.icon))];
  const head = ["時刻", "人口", "上限", "町の人(表示)", "町の人(補正後)", ...WORK.map(w => w[1] + "の担当"), "食料", "木", "金", "石", ...units.map(k => iname(k) + "の完成"), ...D.players.map(p => p.name + "のスコア"), ...(D.graph ? D.players.map(p => p.name + "の人口") : [])];
  const rows = []; for (let t = 0; t <= D.meta.game_end; t += 60) { const i = at(t); rows.push([clock(t), S.pop[i], S.cap[i], D.people.shown[i], D.people.fixed[i], ...WORK.map(w => S[w[0]][i]), S.food[i], S.wood[i], S.gold[i], S.stone[i], ...units.map(k => D.production.events.filter(e => e.kind === "done" && e.icon === k && e.t >= t && e.t < t + 60).length), ...D.players.map(p => D.board[p.id].score[i]), ...(D.graph ? D.players.map(p => { const v = popAt(p, t); return v == null ? null : Math.round(v); }) : [])]); }
  return [head, rows];
}
function table() {
  const [head, rows] = minuteRows(), b = el("button", { textContent: "CSV で保存" });
  b.onclick = () => { const q = v => `"${String(v ?? "").replace(/"/g, '""')}"`, a = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + [head, ...rows].map(r => r.map(q).join(",")).join("\r\n")], { type: "text/csv" })), download: `aoede-${D.id}.csv` }); a.click(); };
  const c = D.quality.check;
  $("table").replaceChildren(el("div", { className: "bar" }, el("h2", { textContent: "1分ごとの値(完成数はその時刻からの1分間)" }), b), el("p", { className: "hint", textContent: `読み取りの検算: 数えた完成数 ${c.produced} 体、人口が増えた回数の合計 ${c.pop_gain}。近いほど生産の読み取りは確かです。${c.techs == null ? "" : `終えた研究と時代の進化は、開始時の1(石の時代)を足して ${c.techs}${c.techs_table == null ? "" : `、戦績表は ${c.techs_table}`}。`}` }),
    el("div", { className: "wrap" }, el("table", { className: "data" }, el("tr", {}, ...head.map(h => el("th", { textContent: h }))), ...rows.map(r => el("tr", {}, ...r.map(v => el("td", { textContent: v ?? "" })))))));
}
function icons_() {
  const used = new Set(D.icons), list = Object.values(ICON).sort((a, b) => a.verified - b.verified || used.has(b.key) - used.has(a.key));
  $("icons").replaceChildren(el("p", { textContent: "生産欄のアイコンと名前の対応です。直すと、すべての試合の表示に反映されます。「推定」は費用と絵から付けた名前で、ゲーム内の表記と違うかもしれません。種類を直したときは、解析の計算をやり直すと数え方にも反映されます。" }),
    el("ul", {}, ...list.map(i => {
      const name = el("input", { value: i.name, maxLength: 40, ariaLabel: "名前" }), kind = el("select", { ariaLabel: "種類" }, ...[["villager", "町の人"], ["unit", "ユニット"], ["tech", "研究"], ["age", "時代の進化"], ["building", "建物"]].map(([v, t]) => el("option", { value: v, textContent: t, selected: v === i.kind }))), st = el("small", { textContent: (i.verified ? "確認済み" : "推定") + (i.catalog ? "・録画では未出" : used.has(i.key) ? "" : "・この試合では未使用") });
      const save = async () => { try { const r = await post("/api/icons", { key: i.key, name: name.value, kind: kind.value }); ICON[i.key] = r; st.textContent = "保存しました"; buildCharts(); events(); table(); selection(); } catch (e) { st.textContent = "保存できませんでした: " + e.message; } };
      name.onchange = kind.onchange = save; return el("li", {}, el("img", { src: `/icons/${i.file}`, alt: i.name }), el("div", {}, name, kind, " ", st));
    })));
}

addEventListener("resize", redraw);
addEventListener("keydown", e => {
  if (!D || $("review").hidden || e.target.matches("input,select,textarea,button") || e.metaKey || e.ctrlKey || e.altKey) return;
  const jump = { ArrowLeft: -10, ArrowRight: 10 }[e.key];
  if (e.key === " " && (e.target !== video || !video.controls)) { e.preventDefault(); toggle(); }
  else if (jump && e.shiftKey) { e.preventDefault(); frameStep(Math.sign(jump)); }
  else if (jump && e.target !== video) { e.preventDefault(); setTime(axis.cursor + jump); }
  else if (e.key === "Escape" && axis.select) $("clear").onclick();
});
start().catch(e => say("読み込めませんでした: " + e.message));
