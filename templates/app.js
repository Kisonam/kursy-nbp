(() => {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const MINUS = "\u2212";
  const NBSP = "\u00a0";
  const DAY = 864e5;
  const MON = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
  const MON_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];

  const series = JSON.parse($("#dane").textContent).map((s) => ({
    ...s,
    label: s.zloto ? "Złoto" : s.kod,
    color: `var(--s-${s.klucz})`,
    pts: s.daty.map((d, i) => ({ t: Date.parse(`${d}T00:00:00Z`), v: s.wartosci[i] })),
  }));
  const byKey = new Map(series.map((s) => [s.klucz, s]));
  const state = { key: series[0].klucz, range: 0, mode: "pct", hidden: new Set() };

  /* ---------------------------------------------------------------- formatowanie */
  const num = (v, d) => {
    const [i, f] = Math.abs(v).toFixed(d).split(".");
    const sign = v < 0 && Number(Math.abs(v).toFixed(d)) !== 0 ? MINUS : "";
    return sign + i.replace(/\B(?=(\d{3})+$)/g, NBSP) + (f ? `,${f}` : "");
  };
  const signed = (v, d) => (Number(v.toFixed(d)) > 0 ? "+" : "") + num(v, d);
  const pct = (v, d = 2) => `${signed(v, d)}%`;
  const dLong = (t) => { const d = new Date(t); return `${d.getUTCDate()} ${MON_GEN[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  const dShort = (t) => { const d = new Date(t); return [d.getUTCDate(), d.getUTCMonth() + 1].map((n) => String(n).padStart(2, "0")).join(".") + `.${d.getUTCFullYear()}`; };
  const dir = (v) => (Math.abs(v) < 0.005 ? "flat" : v > 0 ? "up" : "down");

  /* Wspólny początek zakresu dla wszystkich serii, żeby wykresy zawsze się zgadzały. */
  const lastT = Math.max(...series.map((s) => s.pts[s.pts.length - 1].t));
  const cut = (pts) => {
    if (!state.range) return pts;
    const d = new Date(lastT);
    const day = d.getUTCDate();
    d.setUTCDate(1);
    d.setUTCMonth(d.getUTCMonth() - state.range);
    d.setUTCDate(Math.min(day, new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate()));
    const out = pts.filter((p) => p.t >= d.getTime());
    return out.length > 1 ? out : pts.slice(-2);
  };

  /* ---------------------------------------------------------------- wykres liniowy SVG */
  const el = (tag, attrs = {}, text) => {
    const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const k in attrs) {
      if (k === "stroke" || k === "fill") n.style[k] = attrs[k];
      else n.setAttribute(k, attrs[k]);
    }
    if (text != null) n.textContent = text;
    return n;
  };
  const html = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };

  function niceTicks(lo, hi, n) {
    const raw = (hi - lo) / n;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    const out = [];
    for (let i = Math.ceil(lo / step - 1e-9); i * step <= hi + step * 1e-6; i++) out.push(i * step);
    let dec = 0;
    while (dec < 4 && Math.abs(Math.round(step * 10 ** dec) - step * 10 ** dec) > 1e-6) dec++;
    return { ticks: out, dec };
  }

  function timeTicks(a, b, maxN) {
    const days = (b - a) / DAY;
    const out = [];
    if (days <= 45) {
      const step = Math.max(1, Math.ceil(days / 7 / maxN)) * 7;
      for (let t = b; t >= a; t -= step * DAY) {
        const d = new Date(t);
        out.unshift({ t, text: `${d.getUTCDate()} ${MON[d.getUTCMonth()]}` });
      }
      return out;
    }
    const d = new Date(a);
    let m = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1));
    const all = [];
    while (m.getTime() <= b) {
      all.push(m.getTime());
      m = new Date(Date.UTC(m.getUTCFullYear(), m.getUTCMonth() + 1, 1));
    }
    const step = Math.ceil(all.length / maxN);
    all.filter((_, i) => i % step === 0).forEach((t, i) => {
      const q = new Date(t);
      const withYear = i === 0 || q.getUTCMonth() < step;
      out.push({ t, text: MON[q.getUTCMonth()] + (withYear ? ` ${q.getUTCFullYear()}` : "") });
    });
    return out;
  }

  /* Rozsuwa etykiety na prawym brzegu, zachowując kolejność i granice wykresu. */
  function spread(items, lo, hi, gap) {
    items.sort((p, q) => p.y - q.y);
    items.forEach((it, i) => { it.ly = Math.max(it.y, i ? items[i - 1].ly + gap : lo); });
    for (let i = items.length - 1, max = hi; i >= 0; i--) {
      items[i].ly = Math.min(items[i].ly, max);
      max = items[i].ly - gap;
    }
    return items;
  }

  function lineChart(host) {
    const svg = el("svg", { role: "img", tabindex: "0" });
    const tip = html("div", "tip");
    tip.hidden = true;
    host.append(svg, tip);
    let cfg = null;
    let view = null;
    let idx = -1;

    function draw() {
      if (!cfg) return;
      const W = Math.round(host.clientWidth);
      if (!W) return;
      const small = W < 560;
      const H = small ? 270 : cfg.height;
      const lines = cfg.lines;
      const m = { t: 26, r: small ? (cfg.area ? 64 : 54) : cfg.right, b: 30, l: small ? 42 : 52 };
      svg.replaceChildren();
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);
      svg.setAttribute("aria-label", cfg.aria);

      const ts = [...new Set(lines.flatMap((l) => l.pts.map((p) => p.t)))].sort((p, q) => p - q);
      const vals = lines.flatMap((l) => l.pts.map((p) => p.v));
      let lo = Math.min(...vals, cfg.zero ? 0 : Infinity);
      let hi = Math.max(...vals, cfg.zero ? 0 : -Infinity);
      const pad = (hi - lo || Math.abs(hi) * 0.02 || 1) * 0.1;
      lo -= pad; hi += pad;
      const x = (t) => m.l + ((t - ts[0]) / (ts[ts.length - 1] - ts[0] || 1)) * (W - m.l - m.r);
      const y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);

      const yt = niceTicks(lo, hi, small ? 5 : 7);
      yt.ticks.forEach((v) => {
        const zero = cfg.zero && Math.abs(v) < 1e-9;
        svg.append(el("line", { class: zero ? "axis" : "grid", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
        svg.append(el("text", { class: "tick-y", x: m.l - 10, y: y(v) + 4, "text-anchor": "end" }, cfg.fmtAxis(v, yt.dec)));
      });
      timeTicks(ts[0], ts[ts.length - 1], small ? 4 : 8).forEach((k) => {
        const px = x(k.t);
        if (px < m.l + 12 || px > W - m.r + 2) return;
        svg.append(el("text", { class: "tick-x", x: px, y: H - 8, "text-anchor": "middle" }, k.text));
      });

      const right = [];
      if (cfg.mean != null) {
        svg.append(el("line", { class: "mean", x1: m.l, x2: W - m.r, y1: y(cfg.mean), y2: y(cfg.mean) }));
        right.push({ y: y(cfg.mean), name: "średnia", value: cfg.fmt(cfg.mean) });
      }

      lines.forEach((l) => {
        const d = l.pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`).join("");
        const end = l.pts[l.pts.length - 1];
        if (cfg.area) {
          const base = H - m.b;
          svg.append(el("path", { class: "area", d: `${d}L${x(end.t).toFixed(1)} ${base}L${x(l.pts[0].t).toFixed(1)} ${base}Z`, fill: l.color }));
        }
        svg.append(el("path", { class: "line", d, stroke: l.color, "data-key": l.key }));
      });

      if (cfg.extremes && lines[0].pts.length > 4) {
        const p = lines[0].pts;
        const mark = (pt, word, dy) => {
          const px = x(pt.t);
          const anchor = px < m.l + 50 ? "start" : px > W - m.r - 50 ? "end" : "middle";
          svg.append(el("circle", { class: "pt hollow", cx: px, cy: y(pt.v), r: 4, stroke: lines[0].color }));
          svg.append(el("text", { class: "ext", x: px, y: y(pt.v) + dy, "text-anchor": anchor }, `${word} ${cfg.fmt(pt.v)}`));
        };
        mark(p.reduce((q, r) => (r.v > q.v ? r : q)), "maks.", -12);
        mark(p.reduce((q, r) => (r.v < q.v ? r : q)), "min.", 20);
      }

      lines.forEach((l) => {
        const end = l.pts[l.pts.length - 1];
        svg.append(el("circle", { class: "pt", cx: x(end.t), cy: y(end.v), r: 4.5, fill: l.color }));
        right.push({ y: y(end.v), x: x(end.t), name: cfg.area ? "ostatni" : l.label, value: cfg.fmt(end.v), color: l.color, strong: true });
      });
      const gap = cfg.area ? 34 : 19;
      const lx = W - m.r + (small ? 11 : 16);
      spread(right, m.t, H - m.b - (cfg.area ? 14 : 0), gap).forEach((r) => {
        if (Math.abs(r.ly - r.y) > 3 && r.x != null && !cfg.area) {
          svg.append(el("path", { class: "lead", d: `M${r.x + 6} ${r.y}L${lx - 4} ${r.ly}` }));
        }
        if (cfg.area) {
          svg.append(el("text", { class: "end-name", x: lx, y: r.ly - 3 }, r.name));
          svg.append(el("text", { class: r.strong ? "end-val strong" : "end-val", x: lx, y: r.ly + 12 }, r.value));
        } else {
          const t = el("text", { class: "end-val", x: lx, y: r.ly + 4 });
          t.append(el("tspan", { class: "strong" }, r.name));
          if (!small) t.append(el("tspan", { dx: 5 }, r.value));
          svg.append(t);
        }
      });

      const cross = el("g", { class: "cross" });
      const rule = el("line", { y1: m.t - 8, y2: H - m.b });
      cross.append(rule);
      const dots = lines.map((l) => { const c = el("circle", { class: "pt", r: 4.5, fill: l.color }); cross.append(c); return c; });
      svg.append(cross);
      view = { ts, x, y, W, m, cross, rule, dots, maps: lines.map((l) => new Map(l.pts.map((p) => [p.t, p.v]))) };
      hide();
    }

    function show(i) {
      if (!view) return;
      idx = Math.max(0, Math.min(view.ts.length - 1, i));
      const t = view.ts[idx];
      const px = view.x(t);
      view.rule.setAttribute("x1", px);
      view.rule.setAttribute("x2", px);
      view.cross.classList.add("on");
      tip.replaceChildren(html("p", "tip-d", dLong(t)));
      const rows = [];
      cfg.lines.forEach((l, k) => {
        const v = view.maps[k].get(t);
        view.dots[k].style.display = v == null ? "none" : "";
        if (v == null) return;
        view.dots[k].setAttribute("cx", px);
        view.dots[k].setAttribute("cy", view.y(v));
        rows.push({ l, v });
      });
      if (rows.length > 1) rows.sort((p, q) => q.v - p.v);
      rows.forEach(({ l, v }) => {
        const r = html("p", "tip-r");
        const key = html("i");
        key.style.background = l.color;
        r.append(key, html("span", "", l.label), html("b", "", cfg.fmt(v) + (cfg.unit ? ` ${cfg.unit}` : "")));
        tip.append(r);
      });
      tip.hidden = false;
      const w = tip.offsetWidth;
      const left = px + 16 + w > view.W ? px - 16 - w : px + 16;
      tip.style.transform = `translate(${Math.max(0, Math.round(left))}px, ${view.m.t}px)`;
    }
    function hide() {
      idx = -1;
      tip.hidden = true;
      if (view) view.cross.classList.remove("on");
    }

    svg.addEventListener("pointermove", (e) => {
      if (!view) return;
      const px = e.clientX - svg.getBoundingClientRect().left;
      let best = 0;
      view.ts.forEach((t, i) => { if (Math.abs(view.x(t) - px) < Math.abs(view.x(view.ts[best]) - px)) best = i; });
      show(best);
    });
    svg.addEventListener("pointerleave", hide);
    svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", (e) => {
      if (!view) return;
      const last = view.ts.length - 1;
      const cur = idx < 0 ? last : idx;
      const next = { ArrowLeft: cur - (idx < 0 ? 0 : 1), ArrowRight: cur + 1, Home: 0, End: last }[e.key];
      if (e.key === "Escape") hide();
      if (next == null) return;
      e.preventDefault();
      show(next);
    });
    let width = 0;
    new ResizeObserver(() => {
      if (host.clientWidth !== width) { width = host.clientWidth; draw(); }
    }).observe(host);

    return { set(c) { cfg = c; draw(); }, focus(key) { $$(".line", svg).forEach((p) => p.classList.toggle("faded", !!key && p.dataset.key !== key)); } };
  }

  /* ---------------------------------------------------------------- główny wykres */
  const main = lineChart($("#chart-main"));
  const cmp = lineChart($("#chart-cmp"));

  function renderMain() {
    const s = byKey.get(state.key);
    const pts = cut(s.pts);
    const a = pts[0];
    const b = pts[pts.length - 1];
    const change = (b.v / a.v - 1) * 100;
    const min = pts.reduce((p, q) => (q.v < p.v ? q : p));
    const max = pts.reduce((p, q) => (q.v > p.v ? q : p));
    const mean = pts.reduce((p, q) => p + q.v, 0) / pts.length;
    const f = (v) => num(v, s.miejsca);

    $("#b-name").textContent = s.nazwa;
    const mv = $("#b-move");
    mv.textContent = pct(change);
    mv.className = `delta ${dir(change)}`;
    $("#b-from").textContent = `od ${dLong(a.t)}, z ${f(a.v)} do ${f(b.v)} ${s.jednostka}`;
    const stat = (id, v, note) => { $(id).replaceChildren(v, ...(note ? [html("small", "", note)] : [])); };
    stat("#s-min", f(min.v), dShort(min.t));
    stat("#s-max", f(max.v), dShort(max.t));
    stat("#s-avg", f(mean));
    stat("#s-n", String(pts.length));
    $("#f-csv").href = `dane/${s.klucz}.csv`;
    $("#f-png").href = `wykresy/${s.klucz}.png`;
    $("#panel-wykres").setAttribute("aria-labelledby", `tab-${s.klucz}`);

    main.set({
      lines: [{ key: s.klucz, label: s.label, color: s.color, pts }],
      height: 380, right: 76, area: true, extremes: true, mean, fmt: f, unit: s.jednostka,
      fmtAxis: (v, d) => num(v, Math.max(d, s.miejsca > 2 ? 2 : 0)),
      aria: `${s.nazwa}: ${pct(change)} od ${dLong(a.t)} do ${dLong(b.t)}. Strzałki w lewo i w prawo odczytują kolejne sesje.`,
    });
  }

  /* ---------------------------------------------------------------- porównanie */
  function renderCompare() {
    const isPct = state.mode === "pct";
    /* Złoto (ok. 500 PLN/g) nie ma wspólnej skali z kursami, więc w trybie PLN je pomijamy. */
    const fx = series.filter((s) => !s.zloto);
    const pool = isPct || !fx.length ? series : fx;
    const rows = pool.map((s) => {
      const p = cut(s.pts);
      return { s, pts: isPct ? p.map((q) => ({ t: q.t, v: (q.v / p[0].v - 1) * 100 })) : p, change: (p[p.length - 1].v / p[0].v - 1) * 100, from: p[0].t };
    });
    let shown = rows.filter((r) => !state.hidden.has(r.s.klucz));
    if (!shown.length) { state.hidden.clear(); shown = rows; }

    const legend = $("#cmp-legend");
    const keepFocus = document.activeElement?.dataset?.legend;
    legend.replaceChildren(...rows.map(({ s, change }) => {
      const b = html("button");
      b.type = "button";
      b.dataset.legend = s.klucz;
      b.setAttribute("aria-pressed", String(!state.hidden.has(s.klucz)));
      const k = html("i");
      k.style.background = s.color;
      b.append(k, s.label, html("span", "", pct(change)));
      b.addEventListener("click", () => {
        if (!state.hidden.delete(s.klucz)) state.hidden.add(s.klucz);
        renderCompare();
      });
      b.addEventListener("pointerenter", () => { if (!state.hidden.has(s.klucz)) cmp.focus(s.klucz); });
      b.addEventListener("pointerleave", () => cmp.focus(null));
      return b;
    }));
    if (keepFocus) $(`[data-legend="${keepFocus}"]`, legend)?.focus();

    const sorted = [...rows].sort((p, q) => q.change - p.change);
    const top = sorted[0];
    const low = sorted[sorted.length - 1];
    const name = (r) => `${r.s.zloto ? "złoto" : r.s.kod} (${pct(r.change)})`;
    $("#cmp-sum").textContent = `Zmiana od ${dLong(Math.min(...rows.map((r) => r.from)))}: najwyżej ${name(top)}${low === top ? "" : `, najniżej ${name(low)}`}.`;

    cmp.set({
      lines: shown.map(({ s, pts }) => ({ key: s.klucz, label: s.label, color: s.color, pts })),
      height: 400, right: 122, zero: isPct,
      fmt: isPct ? (v) => pct(v) : (v) => num(v, 4),
      unit: isPct ? "" : "PLN",
      fmtAxis: isPct ? (v, d) => pct(v, d) : (v, d) => num(v, Math.max(d, 2)),
      aria: `Porównanie serii: ${shown.map((r) => `${r.s.label} ${pct(r.change)}`).join(", ")}. Strzałki w lewo i w prawo odczytują kolejne sesje.`,
    });
  }

  /* ---------------------------------------------------------------- sterowanie */
  function select(key, focus) {
    if (!byKey.has(key)) return;
    state.key = key;
    $$(".tile").forEach((t) => {
      const on = t.dataset.series === key;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    renderMain();
  }
  const tiles = $$(".tile");
  tiles.forEach((t, i) => {
    t.addEventListener("click", () => select(t.dataset.series));
    t.addEventListener("keydown", (e) => {
      const n = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: tiles.length - 1 }[e.key];
      if (n == null) return;
      e.preventDefault();
      select(tiles[(n + tiles.length) % tiles.length].dataset.series, true);
    });
  });

  function setRange(r) {
    state.range = r;
    $$("[data-range]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.range) === r)));
    renderMain();
    renderCompare();
  }
  $$("[data-range]").forEach((b) => b.addEventListener("click", () => setRange(Number(b.dataset.range))));
  $$("[data-mode]").forEach((b) => b.addEventListener("click", () => {
    state.mode = b.dataset.mode;
    $$("[data-mode]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
    renderCompare();
  }));

  /* ---------------------------------------------------------------- przelicznik */
  (() => {
    const input = $("#conv-in");
    const sel = $("#conv-sel");
    const out = $("#conv-out");
    const pln = $("#conv-pln");
    let toPln = true;
    const calc = () => {
      const s = byKey.get(sel.value);
      const last = s.pts[s.pts.length - 1];
      const raw = input.value.replace(/[\s\u00a0]/g, "").replace(",", ".");
      const ok = /^\d*\.?\d*$/.test(raw) && raw !== "." && raw !== "";
      input.setAttribute("aria-invalid", String(!ok && raw !== ""));
      out.textContent = ok ? num(toPln ? raw * last.v : raw / last.v, !toPln && s.zloto ? 4 : 2) : "—";
      out.classList.toggle("long", out.textContent.length > 12);
      $("#conv-note").textContent = !ok && raw !== ""
        ? "Wpisz kwotę cyframi, np. 250,50."
        : `1 ${s.zloto ? "g złota" : s.kod} = ${num(last.v, s.miejsca)} PLN. Kantor lub bank zastosuje własny kurs.`;
    };
    $("#conv-swap").addEventListener("click", () => {
      toPln = !toPln;
      $('[data-slot="from"]').append(toPln ? sel : pln);
      $('[data-slot="to"]').append(toPln ? pln : sel);
      calc();
    });
    input.addEventListener("input", calc);
    sel.addEventListener("change", calc);
    $("#conv").addEventListener("submit", (e) => e.preventDefault());
    calc();
  })();

  /* ---------------------------------------------------------------- tabele */
  (() => {
    const body = $("#rates-table tbody");
    const heads = $$("#rates-table [data-sort]");
    heads.forEach((b) => b.addEventListener("click", () => {
      const th = b.closest("th");
      const col = Number(b.dataset.sort);
      const asc = th.getAttribute("aria-sort") ? th.getAttribute("aria-sort") === "descending" : col === 0;
      heads.forEach((o) => o.closest("th").removeAttribute("aria-sort"));
      th.setAttribute("aria-sort", asc ? "ascending" : "descending");
      const val = (r) => r.children[col].dataset.sortVal;
      body.append(...$$("tr", body).sort((p, q) => (col === 0 ? val(p).localeCompare(val(q), "pl") : val(p) - val(q)) * (asc ? 1 : -1)));
    }));

    const toast = $("#toast");
    let timer;
    const say = (msg) => {
      toast.textContent = msg;
      toast.classList.add("on");
      clearTimeout(timer);
      timer = setTimeout(() => toast.classList.remove("on"), 1800);
    };
    $$("[data-copy-value]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(b.dataset.copyValue);
        say(`Skopiowano ${b.dataset.copyLabel}`);
      } catch {
        say("Przeglądarka zablokowała schowek. Zaznacz kurs i skopiuj go ręcznie.");
      }
    }));

    const more = $("#more");
    const extra = $$(".hist .extra");
    if (!extra.length) more.hidden = true;
    const label = more.textContent;
    more.addEventListener("click", () => {
      const open = more.getAttribute("aria-expanded") !== "true";
      extra.forEach((r) => { r.hidden = !open; });
      more.setAttribute("aria-expanded", String(open));
      more.textContent = open ? "Zwiń listę" : label;
      if (!open) $("#historia").scrollIntoView({ block: "start" });
    });
  })();

  /* ---------------------------------------------------------------- gilosz z notowań
     Wzór jak na banknotach: wiązki sinusoid, których środek i szerokość wynikają
     z przebiegu kursów. Nowe notowanie zmienia rysunek. */
  function guilloche() {
    const cv = $("#gilosz");
    const W = cv.clientWidth;
    const H = cv.clientHeight;
    if (!W || !H) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    cv.width = W * dpr;
    cv.height = H * dpr;
    const c = cv.getContext("2d");
    c.scale(dpr, dpr);
    const N = 220;
    const A = Math.min(H, W * 0.42);
    const curves = series.map((s) => {
      const v = s.wartosci;
      const lo = Math.min(...v);
      const span = Math.max(...v) - lo || 1;
      const win = Math.max(2, Math.round(v.length / 9));
      return Array.from({ length: N + 1 }, (_, i) => {
        const at = Math.round((i / N) * (v.length - 1));
        const part = v.slice(Math.max(0, at - win), at + win + 1);
        return (part.reduce((p, q) => p + q, 0) / part.length - lo) / span;
      });
    });
    const band = (mid, amp, { lines, freq, twist, base, color, alpha }) => {
      c.strokeStyle = color;
      c.globalAlpha = alpha;
      c.lineWidth = 0.8;
      for (let k = 0; k < lines; k++) {
        const ph = (k / lines) * Math.PI * 2;
        c.beginPath();
        for (let i = 0; i <= N; i++) {
          const u = i / N;
          const w = A * (0.07 + 0.2 * amp[i]);
          const yy = H * base - A * 0.3 * (mid[i] - 0.5) + w * Math.sin(ph + u * freq) + w * 0.45 * Math.sin(ph * 2 - u * twist);
          if (i) c.lineTo(u * W, yy); else c.moveTo(u * W, yy);
        }
        c.stroke();
      }
    };
    const pick = (i) => curves[i % curves.length];
    band(pick(0), pick(1), { lines: 46, freq: 7.5, twist: 11, base: 0.5, color: "#7fd8c4", alpha: 0.2 });
    band(pick(4), pick(2), { lines: 34, freq: -9, twist: 6.5, base: 0.55, color: "#e3c07a", alpha: 0.15 });
  }

  /* ---------------------------------------------------------------- motyw, nawigacja */
  (() => {
    const btn = $("#theme");
    const root = document.documentElement;
    const sync = () => btn.setAttribute("aria-pressed", String(root.dataset.theme === "dark"));
    btn.addEventListener("click", () => {
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("motyw", root.dataset.theme); } catch { /* tryb prywatny */ }
      sync();
    });
    sync();

    const links = $$(".nav a");
    const secs = links.map((a) => $(a.getAttribute("href")));
    const spy = () => {
      let cur = -1;
      secs.forEach((s, i) => { if (s.getBoundingClientRect().top < innerHeight * 0.4) cur = i; });
      if (innerHeight + scrollY >= document.documentElement.scrollHeight - 4) cur = secs.length - 1;
      links.forEach((a, i) => { if (i === cur) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); });
    };
    addEventListener("scroll", spy, { passive: true });
    spy();
  })();

  /* Stare odnośniki #chart-eur itd. nadal prowadzą do właściwego wykresu. */
  const old = /^#chart-(\w+)$/.exec(location.hash);
  if (old && byKey.has(old[1])) {
    state.key = old[1];
    $("#notowania").scrollIntoView();
  }
  select(state.key);
  setRange(0);
  guilloche();
  new ResizeObserver(guilloche).observe($("#gilosz"));
})();
