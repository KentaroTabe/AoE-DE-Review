// 横軸(ゲーム内の秒)を共有するグラフ。描くだけで、データの意味は知らない。
"use strict";
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || n;
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const clock = s => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

function niceMax(v, ticks = 4) {
  if (!(v > 0)) return { max: 1, step: 1 };
  const raw = v / ticks, p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw && (s >= 1 || v < 1)) || 10 * p;
  return { max: Math.ceil(v / step - 1e-9) * step, step };
}

// axis: {from, to, cursor, select:[a,b]|null, hover}。すべてのグラフが同じ物を見る。
class Chart {
  static left = 52; static right = 14;
  constructor(axis, height, title) {
    Object.assign(this, { axis, height, layers: [], series: [], format: v => String(Math.round(v)) });
    this.canvas = el("canvas", { height });
    this.legend = el("div", { className: "legend" });
    this.tools = el("div", { className: "seg" });
    this.foot = el("p", { className: "foot" });
    this.root = el("div", { className: "chart" }, el("div", { className: "bar" }, el("h2", { textContent: title }), this.tools, this.legend), this.canvas, this.foot);
    this.canvas.setAttribute("role", "img"); this.canvas.setAttribute("aria-label", title);
  }
  modes(list, onpick) {
    this.tools.replaceChildren(...list.map(([id, name]) => {
      const b = el("button", { textContent: name, type: "button" });
      b.setAttribute("aria-pressed", id === this.mode);
      b.onclick = () => { this.mode = id; [...this.tools.children].forEach(x => x.setAttribute("aria-pressed", x === b)); onpick(); };
      return b;
    }));
  }
  setLegend(items) {
    this.legend.replaceChildren(...items.map(s => {
      const k = el("i", { className: "key" + (s.line ? " line" : "") }); k.style.background = s.color;
      if (s.dash) k.style.background = `repeating-linear-gradient(90deg,${s.color} 0 4px,transparent 4px 7px)`;
      return el("span", {}, k, s.name);
    }));
  }
  x(t) { const { from, to } = this.axis; return Chart.left + (t - from) / (to - from) * (this.w - Chart.left - Chart.right); }
  t(px) { const { from, to } = this.axis; return from + (px - Chart.left) / (this.w - Chart.left - Chart.right) * (to - from); }
  y(v) { return this.y0 - v / this.max * (this.y0 - this.top); }
  // 可視範囲の点を画面の細かさまで間引く。欠測(null)は切れ目として残す
  points(ts, vs) {
    const { from, to } = this.axis, out = []; let last = -1e9, pend = null;
    for (let i = 0; i < ts.length; i++) {
      if ((ts[i + 1] ?? ts[i]) < from || (ts[i - 1] ?? ts[i]) > to) continue;
      const px = this.x(ts[i]);
      if (vs[i] == null) { if (pend) out.push(pend); pend = null; out.push(null); last = -1e9; continue; }
      if (px - last >= .8) { out.push([px, vs[i], i]); last = px; pend = null; } else pend = [px, vs[i], i];
    }
    if (pend) out.push(pend);
    return out;
  }
  line(ts, vs, color, { dash, width = 2 } = {}) {
    const g = this.g; g.beginPath(); let pen = false;
    for (const p of this.points(ts, vs)) { if (!p) { pen = false; continue; } pen ? g.lineTo(p[0], this.y(p[1])) : g.moveTo(p[0], this.y(p[1])); pen = true; }
    g.strokeStyle = color; g.lineWidth = width; g.lineJoin = g.lineCap = "round"; g.setLineDash(dash || []); if (dash) g.lineCap = "butt"; g.stroke(); g.setLineDash([]);
  }
  area(ts, lo, hi, color, alpha = 1) {
    const g = this.g; let run = [];
    const flush = () => {
      if (run.length > 1) {
        g.beginPath(); run.forEach(([x, a, b], i) => i ? g.lineTo(x, this.y(b)) : g.moveTo(x, this.y(b)));
        for (let i = run.length - 1; i >= 0; i--) g.lineTo(run[i][0], this.y(run[i][1]));
        g.closePath(); g.globalAlpha = alpha; g.fillStyle = color; g.fill(); g.globalAlpha = 1;
      }
      run = [];
    };
    for (const p of this.points(ts, hi)) p && lo[p[2]] != null ? run.push([p[0], lo[p[2]], p[1]]) : flush();
    flush();
  }
  draw() {
    const w = this.canvas.clientWidth, h = this.height, r = devicePixelRatio || 1;
    if (!w) return;
    this.w = w; this.top = 8; this.y0 = h - 20;
    this.canvas.style.height = h + "px";
    if (this.canvas.width !== Math.round(w * r) || this.canvas.height !== Math.round(h * r)) { this.canvas.width = Math.round(w * r); this.canvas.height = Math.round(h * r); }
    const g = this.g = this.canvas.getContext("2d"); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, h);
    g.font = "11px -apple-system, 'Hiragino Sans', sans-serif";
    const { max, step } = niceMax(this.peak ? this.peak() : 1); this.max = max;
    g.lineWidth = 1; g.textBaseline = "middle"; g.textAlign = "right";
    if (!this.lanes) for (let v = 0; v <= max + 1e-9; v += step) {
      const y = Math.round(this.y(v)) + .5; g.strokeStyle = "#2e2e2e"; g.beginPath(); g.moveTo(Chart.left, y); g.lineTo(w - Chart.right, y); g.stroke();
      g.fillStyle = css("--sub"); g.fillText(this.format(v), Chart.left - 6, y);
    }
    const span = this.axis.to - this.axis.from, tick = [10, 30, 60, 120, 300, 600].find(s => span / s <= 14) || 1200;
    g.textAlign = "center"; g.textBaseline = "top";
    for (let t = Math.ceil(this.axis.from / tick) * tick; t <= this.axis.to; t += tick) { g.fillStyle = css("--sub"); g.fillText(clock(t), this.x(t), this.y0 + 5); }
    g.save(); g.beginPath(); g.rect(Chart.left, 0, w - Chart.left - Chart.right, this.y0 + 1); g.clip();
    const s = this.axis.select; if (s) { g.fillStyle = "#338ced26"; g.fillRect(this.x(s[0]), 0, this.x(s[1]) - this.x(s[0]), this.y0); }
    this.paint(g);
    const mark = (t, color, wd) => { if (t == null) return; const x = this.x(t); g.strokeStyle = color; g.lineWidth = wd; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, this.y0); g.stroke(); };
    mark(this.axis.hover, "#9c9c9c", 1); mark(this.axis.cursor, "#fff", 1.5);
    g.restore();
  }
}

// 値を読むための吹き出し。名前は外から来た文字なので textContent だけで入れる
const Tip = {
  show(x, y, head, rows) {
    const t = document.getElementById("tip");
    t.replaceChildren(el("div", { className: "t", textContent: head }), ...rows.map(r => {
      const k = el("i", { className: "key line" }); k.style.background = r.color || "transparent";
      return el("div", {}, k, el("b", { textContent: r.value }), el("span", { className: "t", textContent: r.name }));
    }));
    t.hidden = false; const b = t.getBoundingClientRect();
    t.style.left = Math.min(x + 14, innerWidth - b.width - 8) + "px"; t.style.top = Math.max(8, Math.min(y + 14, innerHeight - b.height - 8)) + "px";
  },
  hide() { document.getElementById("tip").hidden = true; },
};
