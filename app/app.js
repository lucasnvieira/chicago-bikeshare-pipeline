// Draws the report charts as SVG from window.BIKES (app/data.js), using the CSS color tokens
// so the charts follow the light and dark themes.
const D = window.BIKES;
const SVG_NS = "http://www.w3.org/2000/svg";
// The English page (en/index.html) reuses this file: pick labels and number format from <html lang>.
const EN = document.documentElement.lang.startsWith("en");
const LOCALE = EN ? "en-US" : "pt-BR";
const T = EN ? {
  pendulum: "Arrivals minus departures per hour at five Loop stations, weekdays",
  pendTip: (h, a, d, n) => `${h}:00: ${a} arrivals, ${d} departures, net ${n} per hour`,
  hour: (h) => `${h}h`,
  map: "Map of the busy stations in Chicago, by how far they fall during the day",
  mapTip: (s, l, n) => `${s}: lowest point ${l}, end-of-day net ${n}`,
  lake: ["Lake", "Michigan"],
  dip: "End-of-day net and lowest point of the day by station",
  dipEnd: (s, v) => `${s}: end-of-day net ${v}`,
  dipLow: (s, v, c) => `${s}: lowest point ${v} (${c} docks)`,
  monthly: "Valid trips per month, members and casual riders",
  thousands: (v) => `${v}k`,
  months: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  series: [["casual", "global", "casual"], ["member", "campinas", "members"]],
  monthTip: (m, v, l) => `${m}: ${v} ${l} trips`,
} : {
  pendulum: "Chegadas menos saídas por hora em cinco estações do Loop, dias úteis",
  pendTip: (h, a, d, n) => `${h}h: ${a} chegadas, ${d} saídas, saldo ${n} por hora`,
  hour: (h) => `${h}h`,
  map: "Mapa das estações movimentadas de Chicago, pela queda durante o dia",
  mapTip: (s, l, n) => `${s}: ponto mais baixo ${l}, saldo no fim do dia ${n}`,
  lake: ["Lago", "Michigan"],
  dip: "Saldo do fim do dia e ponto mais baixo do dia por estação",
  dipEnd: (s, v) => `${s}: saldo no fim do dia ${v}`,
  dipLow: (s, v, c) => `${s}: ponto mais baixo ${v} (${c} vagas)`,
  monthly: "Viagens válidas por mês, membros e avulsos",
  thousands: (v) => `${v} mil`,
  months: ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"],
  series: [["casual", "global", "avulsos"], ["member", "campinas", "membros"]],
  monthTip: (m, v, l) => `${m}: ${v} viagens de ${l}`,
};

function svg(tag, attrs = {}, parent) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
}

// A value that rounds to zero is written without a sign (data.js keeps -0.0 from small negative sums).
const num = (v, digits = 1) => {
  const text = v.toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return /^-0([.,]0+)?$/.test(text) ? text.slice(1) : text.replace("-", "−");
};
const signed = (v, digits = 1) => (v > 0 ? "+" : "") + num(v, digits);

function tip(el, text) {
  svg("title", {}, el).textContent = text;
}

function niceTicks(min, max, count) {
  const step0 = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= step0);
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return ticks;
}

// 1. Weekday net flow per hour for five Loop stations.
function pendulum(container) {
  const W = 720, H = 300, m = { t: 16, r: 12, b: 34, l: 44 };
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.pendulum }, container);
  const vals = D.pendulum.map((d) => d.net);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const ticks = niceTicks(lo, hi, 5);
  const y0 = Math.min(ticks[0], lo), y1 = Math.max(ticks[ticks.length - 1], hi);
  const y = (v) => m.t + (H - m.t - m.b) * (1 - (v - y0) / (y1 - y0));
  const bw = (W - m.l - m.r) / 24;
  const x = (h) => m.l + h * bw;
  for (const t of ticks) {
    svg("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: t === 0 ? "linha-zero" : "grade-linha" }, root);
    svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", class: "eixo-texto" }, root).textContent = num(t, 0);
  }
  for (const d of D.pendulum) {
    const top = y(Math.max(d.net, 0)), bottom = y(Math.min(d.net, 0));
    const bar = svg("rect", { x: x(d.hour) + 2, y: top, width: bw - 4, height: Math.max(bottom - top, 0.5), rx: 2, class: d.net >= 0 ? "barra-chega" : "barra-sai" }, root);
    tip(bar, T.pendTip(d.hour, num(d.arrivals), num(d.departures), signed(d.net)));
    if (d.hour % 2 === 0) svg("text", { x: x(d.hour) + bw / 2, y: H - m.b + 18, "text-anchor": "middle", class: "eixo-texto" }, root).textContent = T.hour(d.hour);
  }
}

// 2. Busy stations on the map; the ones that fall 5+ bikes are drawn on top.
const MAP_NORTH = 42.012; // three stations further north, in Evanston, stay out of the frame (none falls 5+ bikes)
function stationMap(container) {
  const rows = D.stations.filter((r) => r.lat <= MAP_NORTH);
  const W = 330, pad = 12;
  const lats = rows.map((r) => r.lat), lngs = rows.map((r) => r.lng);
  const south = Math.min(...lats), north = Math.max(...lats), west = Math.min(...lngs), east = Math.max(...lngs);
  const k = Math.cos((north + south) / 2 * Math.PI / 180); // a degree of longitude is shorter than one of latitude
  const scale = (W - 2 * pad) / ((east - west) * k);
  const H = Math.round((north - south) * scale + 2 * pad);
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.map }, container);
  const lake = svg("text", { x: W - pad, y: H * 0.24, "text-anchor": "end", class: "lago" }, root);
  T.lake.forEach((word, i) => { svg("tspan", { x: W - pad, dy: i ? 16 : 0 }, lake).textContent = word; });
  const place = (name, lat, lng, anchor) => {
    svg("text", { x: pad + (lng - west) * k * scale, y: pad + (north - lat) * scale, "text-anchor": anchor, class: "bairro" }, root).textContent = name;
  };
  place("Loop", 41.8765, -87.6035, "start");
  place("Hyde Park", 41.7935, -87.6115, "end");
  const order = ["other", "hidden", "visible"];
  for (const r of [...rows].sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group))) {
    const x = (pad + (r.lng - west) * k * scale).toFixed(1), y = (pad + (north - r.lat) * scale).toFixed(1);
    // A dark diamond, as in the Tableau dashboard, so the group does not depend on color alone.
    const dot = r.group === "visible"
      ? svg("path", { d: `M${x} ${y}m0-7l7 7l-7 7l-7-7z`, class: "estacao visible" }, root)
      : svg("circle", { cx: x, cy: y, r: r.group === "other" ? 3 : 5.5, class: `estacao ${r.group}` }, root);
    tip(dot, T.mapTip(r.station, signed(r.low), signed(r.net)));
  }
}

// 3. End-of-day balance vs lowest point of the day, busy stations with the deepest dip.
function dip(container) {
  const rows = D.dip;
  const rowH = 30, W = 720, m = { t: 10, r: 16, b: 34, l: 230 };
  const H = m.t + m.b + rowH * rows.length;
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.dip }, container);
  const lo = Math.min(...rows.map((r) => r.low)), hi = Math.max(0, ...rows.map((r) => r.net));
  const ticks = niceTicks(lo, hi, 6);
  const x0 = Math.min(ticks[0], lo), x1 = Math.max(ticks[ticks.length - 1], hi);
  const x = (v) => m.l + (W - m.l - m.r) * (v - x0) / (x1 - x0);
  for (const t of ticks) {
    svg("line", { x1: x(t), x2: x(t), y1: m.t, y2: H - m.b, class: t === 0 ? "linha-zero" : "grade-linha" }, root);
    svg("text", { x: x(t), y: H - m.b + 18, "text-anchor": "middle", class: "eixo-texto" }, root).textContent = num(t, 0);
  }
  rows.forEach((r, i) => {
    const cy = m.t + rowH * i + rowH / 2;
    svg("text", { x: m.l - 10, y: cy + 4, "text-anchor": "end", class: "rotulo-linha" }, root).textContent = r.station;
    svg("line", { x1: x(r.low), x2: x(r.net), y1: cy, y2: cy, class: "haste" }, root);
    tip(svg("circle", { cx: x(r.net), cy, r: 6, class: "ponto-fim" }, root), T.dipEnd(r.station, signed(r.net, 2)));
    tip(svg("circle", { cx: x(r.low), cy, r: 6, class: "ponto-baixo" }, root), T.dipLow(r.station, signed(r.low, 2), r.capacity));
  });
}

// 4. Monthly valid trips, members and casual riders.
function monthly(container) {
  const W = 720, H = 260, m = { t: 16, r: 90, b: 34, l: 56 };
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.monthly }, container);
  const rows = D.monthly;
  const hi = Math.max(...rows.map((r) => r.member));
  const ticks = niceTicks(0, hi, 4);
  const y1 = Math.max(ticks[ticks.length - 1], hi);
  const y = (v) => m.t + (H - m.t - m.b) * (1 - v / y1);
  const x = (i) => m.l + (W - m.l - m.r) * i / (rows.length - 1);
  for (const t of ticks) {
    svg("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: t === 0 ? "linha-zero" : "grade-linha" }, root);
    svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", class: "eixo-texto" }, root).textContent = t === 0 ? "0" : T.thousands(num(t / 1000, 0));
  }
  rows.forEach((r, i) => {
    const [ano, mes] = r.month.split("-");
    svg("text", { x: x(i), y: H - m.b + 18, "text-anchor": "middle", class: "eixo-texto" }, root).textContent = `${T.months[+mes - 1]}${i === 0 || mes === "01" ? "/" + ano.slice(2) : ""}`;
  });
  for (const [key, cls, label] of T.series) {
    const pts = rows.map((r, i) => `${x(i)},${y(r[key])}`).join(" ");
    svg("polyline", { points: pts, class: `serie ${cls}` }, root);
    rows.forEach((r, i) => tip(svg("circle", { cx: x(i), cy: y(r[key]), r: 4, class: `ponto ${cls}` }, root), T.monthTip(r.month, r[key].toLocaleString(LOCALE), label)));
    const last = rows[rows.length - 1];
    svg("text", { x: x(rows.length - 1) + 10, y: y(last[key]) + 4, class: "rotulo-fim" }, root).textContent = label;
  }
}

function capacityTable(tbody) {
  for (const r of D.capacity) {
    const tr = document.createElement("tr");
    for (const v of [r.station, r.capacity, num(r.swing), num(r.share * 100) + "%"]) {
      const td = document.createElement("td");
      td.textContent = v;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

// ---------- theme and start ----------
document.querySelector("button.tema").addEventListener("click", () => {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("theme", root.dataset.theme); } catch (e) {}
});

pendulum(document.getElementById("pendulo"));
stationMap(document.getElementById("mapa-estacoes"));
dip(document.getElementById("queda-grafico"));
monthly(document.getElementById("mensal"));
capacityTable(document.getElementById("tabela-capacidade"));
