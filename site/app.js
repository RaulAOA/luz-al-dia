/* Luz al día: dibuja la web a partir de data/luz.json (generado por el pipeline). */
"use strict";

const NF = (d) => new Intl.NumberFormat("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d });
const kwh = (eurMwh) => `${NF(3).format(eurMwh / 1000)}`; // €/MWh → €/kWh
const pad = (h) => String(h).padStart(2, "0");
const DAY_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "short", day: "numeric", month: "short" });
const LONG_FMT = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long" });
const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const asDate = (iso) => new Date(`${iso}T12:00:00`);
const madridToday = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Madrid" }).format(new Date());

const MIX_COLORS = {
  "Eólica": "#2a9d8f",
  "Solar fotovoltaica": "#f4b400",
  "Hidráulica": "#3b82c4",
  "Otras renovables": "#7cb342",
  "Nuclear": "#8e6bbf",
  "Ciclo combinado": "#d9784b",
  "Cogeneración y residuos": "#9c7a5b",
  "Carbón y fuel": "#5c6068",
};
const RENEWABLE_GROUPS = ["Eólica", "Solar fotovoltaica", "Hidráulica", "Otras renovables"];

let DATA = null;
const charts = {};
const state = { day: null, range: 365 };

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

function draw(id, config) {
  charts[id]?.destroy();
  charts[id] = new Chart(document.getElementById(id), config);
}

function baseOptions(extra = {}) {
  const ink = css("--muted");
  const grid = css("--line");
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 400 },
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { labels: { color: ink, boxWidth: 12, boxHeight: 12, useBorderRadius: true, borderRadius: 3 } },
      tooltip: { backgroundColor: css("--ink"), titleColor: css("--surface"), bodyColor: css("--surface"), padding: 10, cornerRadius: 8 },
    },
    scales: {
      x: { ticks: { color: ink, maxRotation: 0, autoSkipPadding: 14 }, grid: { display: false }, border: { color: grid } },
      y: { ticks: { color: ink }, grid: { color: grid }, border: { display: false } },
    },
    ...extra,
  };
}

/* ---------- 1. Precio por hora ---------- */

function renderDayChips() {
  const box = document.getElementById("day-chips");
  const today = madridToday();
  box.replaceChildren(
    ...DATA.recientes.map((d) => {
      const label = d.fecha === today ? "Hoy" : d.fecha > today ? "Mañana" : DAY_FMT.format(asDate(d.fecha));
      return el(
        "button",
        { class: "chip", role: "tab", "aria-selected": String(d.fecha === state.day), onclick: () => { state.day = d.fecha; renderDay(); } },
        label,
        d.fecha > today ? el("span", { class: "tag" }, "nuevo") : ""
      );
    })
  );
}

function kpi(label, value, sub = "", cls = "") {
  return el("div", { class: `kpi ${cls}` }, el("span", { class: "kpi-label" }, label), el("span", { class: "kpi-value" }, ...value), sub ? el("span", { class: "kpi-sub" }, ...[].concat(sub)) : "");
}

function renderDay() {
  renderDayChips();
  const day = DATA.recientes.find((d) => d.fecha === state.day);
  const hours = day.horas;
  const valid = hours.map((h) => h.pvpc).filter((v) => v != null).sort((a, b) => a - b);
  const t1 = valid[Math.floor(valid.length / 3)];
  const t2 = valid[Math.floor((2 * valid.length) / 3)];

  // Comparación con la media de los 30 días anteriores
  const prev = DATA.diario.filter((d) => d.fecha < day.fecha && d.pvpc_media != null).slice(-30);
  const prevAvg = prev.reduce((s, d) => s + d.pvpc_media, 0) / (prev.length || 1);
  const diff = prev.length ? ((day.media - prevAvg) / prevAvg) * 100 : null;
  const diffNode = diff == null ? "" : el("span", { class: diff > 0 ? "up" : "down" }, `${diff > 0 ? "▲" : "▼"} ${NF(0).format(Math.abs(diff))} %`);

  const best = day.mejor_franja;
  document.getElementById("day-kpis").replaceChildren(
    kpi("Precio medio · " + LONG_FMT.format(asDate(day.fecha)), [kwh(day.media), el("small", {}, " €/kWh")], diffNode ? [diffNode, " frente a los 30 días anteriores"] : ""),
    kpi("Hora más barata", [`${pad(day.mas_barata.hora)}:00`], `${kwh(day.mas_barata.pvpc)} €/kWh`),
    kpi("Hora más cara", [`${pad(day.mas_cara.hora)}:00`], `${kwh(day.mas_cara.pvpc)} €/kWh`),
    best
      ? kpi("Mejor franja para la lavadora", [`${pad(best.desde)}–${pad(best.hasta)} h`], `${kwh(best.pvpc)} €/kWh de media`, "highlight")
      : ""
  );

  const bestStart = best ? hours.findIndex((h) => h.hora === best.desde) : -1;
  const inBest = (i) => bestStart >= 0 && i >= bestStart && i < bestStart + 3;
  const colors = hours.map((h) => (h.pvpc == null ? css("--line") : h.pvpc <= t1 ? css("--cheap") : h.pvpc <= t2 ? css("--mid") : css("--dear")));
  draw("c-day", {
    type: "bar",
    data: {
      labels: hours.map((h, i) => (i > 0 && h.hora === hours[i - 1].hora ? `${pad(h.hora)}h*` : `${pad(h.hora)}h`)),
      datasets: [{
        label: "PVPC €/kWh",
        data: hours.map((h) => (h.pvpc == null ? null : h.pvpc / 1000)),
        backgroundColor: colors,
        borderColor: hours.map((_, i) => (inBest(i) ? css("--best") : "transparent")),
        borderWidth: hours.map((_, i) => (inBest(i) ? 2 : 0)),
        borderRadius: 5,
        borderSkipped: false,
      }],
    },
    options: baseOptions({
      plugins: {
        legend: { display: false },
        tooltip: {
          ...baseOptions().plugins.tooltip,
          callbacks: {
            title: (items) => `${pad(hours[items[0].dataIndex].hora)}:00 – ${pad((hours[items[0].dataIndex].hora + 1) % 24)}:00`,
            label: (item) => `${NF(3).format(item.raw)} €/kWh`,
          },
        },
      },
      scales: {
        ...baseOptions().scales,
        y: { ...baseOptions().scales.y, title: { display: true, text: "€/kWh", color: css("--muted") }, ticks: { color: css("--muted"), callback: (v) => NF(2).format(v) } },
      },
    }),
  });
}

/* ---------- 2. Evolución ---------- */

const RANGES = [["90 días", 90], ["1 año", 365], ["Todo", 0]];

function renderRangeChips() {
  document.getElementById("range-chips").replaceChildren(
    ...RANGES.map(([label, days]) =>
      el("button", { class: "chip", role: "tab", "aria-selected": String(state.range === days), onclick: () => { state.range = days; renderEvolution(); } }, label)
    )
  );
}

function renderEvolution() {
  renderRangeChips();
  const rows = DATA.diario.filter((d) => d.pvpc_media != null);
  const shown = state.range ? rows.slice(-state.range) : rows;
  draw("c-evo", {
    type: "line",
    data: {
      labels: shown.map((d) => d.fecha),
      datasets: [
        { label: "PVPC (hogares)", data: shown.map((d) => d.pvpc_media), borderColor: css("--series-1"), backgroundColor: css("--series-1"), borderWidth: 1.8, pointRadius: 0, tension: 0.2 },
        { label: "Mercado mayorista", data: shown.map((d) => d.spot_media), borderColor: css("--series-2"), backgroundColor: css("--series-2"), borderWidth: 1.4, pointRadius: 0, tension: 0.2 },
      ],
    },
    options: baseOptions({
      plugins: {
        ...baseOptions().plugins,
        tooltip: { ...baseOptions().plugins.tooltip, callbacks: { title: (i) => LONG_FMT.format(asDate(i[0].label)), label: (i) => `${i.dataset.label}: ${NF(1).format(i.raw)} €/MWh` } },
      },
      scales: {
        x: { ...baseOptions().scales.x, ticks: { ...baseOptions().scales.x.ticks, maxTicksLimit: 8, callback: function (v) { const d = asDate(this.getLabelForValue(v)); return `${MONTHS[d.getMonth()]} ${String(d.getFullYear()).slice(2)}`; } } },
        y: { ...baseOptions().scales.y, title: { display: true, text: "€/MWh", color: css("--muted") } },
      },
    }),
  });

  // Media mensual por año
  const years = [...new Set(DATA.mensual.map((m) => m.mes.slice(0, 4)))];
  const palette = ["#b9bec7", "#8f96a3", "#3563c9", css("--series-1")];
  draw("c-years", {
    type: "bar",
    data: {
      labels: MONTHS,
      datasets: years.map((y, i) => ({
        label: y,
        data: MONTHS.map((_, m) => DATA.mensual.find((r) => r.mes === `${y}-${pad(m + 1)}`)?.pvpc_media ?? null),
        backgroundColor: palette[Math.max(0, palette.length - years.length + i)],
        borderRadius: 3,
      })),
    },
    options: baseOptions({
      plugins: { ...baseOptions().plugins, tooltip: { ...baseOptions().plugins.tooltip, callbacks: { label: (i) => `${i.dataset.label}: ${NF(1).format(i.raw)} €/MWh` } } },
      scales: { ...baseOptions().scales, y: { ...baseOptions().scales.y, title: { display: true, text: "PVPC medio, €/MWh", color: css("--muted") } } },
    }),
  });
}

/* ---------- 3. Mix y renovables ---------- */

function rolling(values, n) {
  return values.map((_, i) => {
    const w = values.slice(Math.max(0, i - n + 1), i + 1).filter((v) => v != null);
    return w.length ? w.reduce((a, b) => a + b, 0) / w.length : null;
  });
}

function renderMix() {
  const months = [...new Set(DATA.mix_mensual.map((m) => m.mes))].slice(-24);
  const groups = Object.keys(MIX_COLORS);
  draw("c-mix", {
    type: "bar",
    data: {
      labels: months.map((m) => `${MONTHS[+m.slice(5) - 1]} ${m.slice(2, 4)}`),
      datasets: groups.map((g) => ({
        label: g,
        data: months.map((m) => DATA.mix_mensual.find((r) => r.mes === m && r.grupo === g)?.gwh ?? 0),
        backgroundColor: MIX_COLORS[g],
        stack: "mix",
      })),
    },
    options: baseOptions({
      plugins: {
        ...baseOptions().plugins,
        legend: { position: "bottom", labels: { ...baseOptions().plugins.legend.labels, font: { size: 11 } } },
        tooltip: { ...baseOptions().plugins.tooltip, callbacks: { label: (i) => `${i.dataset.label}: ${NF(0).format(i.raw)} GWh${RENEWABLE_GROUPS.includes(i.dataset.label) ? " ♻" : ""}` } },
      },
      scales: {
        x: { ...baseOptions().scales.x, stacked: true },
        y: { ...baseOptions().scales.y, stacked: true, title: { display: true, text: "GWh", color: css("--muted") } },
      },
    }),
  });

  const rows = DATA.diario.filter((d) => d.pct_renovable != null).slice(-365);
  draw("c-ren", {
    type: "line",
    data: {
      labels: rows.map((d) => d.fecha),
      datasets: [{
        label: "% renovable",
        data: rolling(rows.map((d) => d.pct_renovable), 7),
        borderColor: MIX_COLORS["Eólica"],
        backgroundColor: MIX_COLORS["Eólica"] + "33",
        fill: true,
        pointRadius: 0,
        borderWidth: 2,
        tension: 0.3,
      }],
    },
    options: baseOptions({
      plugins: { legend: { display: false }, tooltip: { ...baseOptions().plugins.tooltip, callbacks: { title: (i) => LONG_FMT.format(asDate(i[0].label)), label: (i) => `${NF(1).format(i.raw)} % renovable` } } },
      scales: {
        x: { ...baseOptions().scales.x, ticks: { ...baseOptions().scales.x.ticks, maxTicksLimit: 6, callback: function (v) { const d = asDate(this.getLabelForValue(v)); return `${MONTHS[d.getMonth()]} ${String(d.getFullYear()).slice(2)}`; } } },
        y: { ...baseOptions().scales.y, min: 0, max: 100, ticks: { color: css("--muted"), callback: (v) => `${v} %` } },
      },
    }),
  });
}

/* ---------- 4. Correlación ---------- */

function renderCorrelation() {
  const last = DATA.diario.filter((d) => d.pct_renovable != null && d.spot_media != null).slice(-365);
  draw("c-corr", {
    type: "scatter",
    data: { datasets: [{ label: "Días del último año", data: last.map((d) => ({ x: d.pct_renovable, y: d.spot_media, fecha: d.fecha })), backgroundColor: css("--series-2") + "99", pointRadius: 3.5, pointHoverRadius: 6 }] },
    options: baseOptions({
      interaction: { mode: "nearest", intersect: true },
      plugins: { legend: { display: false }, tooltip: { ...baseOptions().plugins.tooltip, callbacks: { title: (i) => LONG_FMT.format(asDate(i[0].raw.fecha)), label: (i) => `${NF(0).format(i.raw.x)} % renovable · ${NF(1).format(i.raw.y)} €/MWh` } } },
      scales: {
        x: { ...baseOptions().scales.x, type: "linear", grid: { color: css("--line") }, title: { display: true, text: "% de generación renovable", color: css("--muted") }, ticks: { color: css("--muted"), callback: (v) => `${v} %` } },
        y: { ...baseOptions().scales.y, title: { display: true, text: "Precio mayorista, €/MWh", color: css("--muted") } },
      },
    }),
  });

  const { r, n } = DATA.correlacion;
  const strength = Math.abs(r) >= 0.7 ? "fuerte" : Math.abs(r) >= 0.4 ? "moderada" : "débil";
  const sorted = [...last].sort((a, b) => a.pct_renovable - b.pct_renovable);
  const q = Math.floor(sorted.length / 4);
  const avg = (arr) => arr.reduce((s, d) => s + d.spot_media, 0) / arr.length;
  const low = avg(sorted.slice(0, q));
  const high = avg(sorted.slice(-q));
  document.getElementById("insight").replaceChildren(
    el("span", { class: "big" }, `r = ${NF(2).format(r)}`),
    el("p", {}, `Relación ${r < 0 ? "inversa" : "directa"} ${strength} entre el peso de las renovables y el precio mayorista en ${n} días.`),
    el("p", {}, "En el cuarto de días con ", el("b", {}, "más renovables"), " el precio medio fue de ", el("b", {}, `${NF(0).format(high)} €/MWh`), "; en el cuarto con ", el("b", {}, "menos"), `, de ${NF(0).format(low)} €/MWh.`),
    el("p", { class: "note" }, "Correlación no es causalidad: también influyen el precio del gas, la demanda o las interconexiones. Aun así, el viento y el sol desplazan a las centrales más caras en el mercado marginalista.")
  );
}

/* ---------- arranque ---------- */

function renderAll() {
  renderDay();
  renderEvolution();
  renderMix();
  renderCorrelation();
}

async function init() {
  try {
    const res = await fetch("data/luz.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    DATA = await res.json();
  } catch (e) {
    document.querySelector("main").prepend(el("p", { class: "error" }, `No se pudieron cargar los datos (${e.message}).`));
    document.getElementById("updated").textContent = "Sin datos";
    return;
  }
  const updated = new Date(DATA.meta.actualizado);
  document.getElementById("updated").textContent =
    `Actualizado ${updated.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Madrid" })} · datos desde ${DATA.meta.precios_desde.slice(0, 4)}`;

  const today = madridToday();
  const days = DATA.recientes.map((d) => d.fecha);
  state.day = days.includes(today) ? today : days[days.length - 1];

  Chart.defaults.font.family = css("--sans");
  renderAll();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", renderAll);
}

window.addEventListener("DOMContentLoaded", () => {
  if (window.Chart) init();
  else window.addEventListener("load", init, { once: true });
});
