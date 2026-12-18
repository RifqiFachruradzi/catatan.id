// Dependency-free SVG charts. Categorical slots in fixed order (validated dark-mode
// palette); one y-axis per chart; thin marks with rounded data ends; hover tooltips;
// click handlers for drill-down; every chart has a table view.
import { esc, axisFmt, money, $ } from './core.js';

export const SERIES = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)', 'var(--s5)', 'var(--s6)', 'var(--s7)', 'var(--s8)'];
const NS = 'http://www.w3.org/2000/svg';

function niceTicks(min, max, count = 5) {
  if (min === max) { max = min + 1; }
  const span = max - min;
  const step0 = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const err = step0 / mag;
  const step = (err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1) * mag;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Math.round(v / step) * step);
  return ticks;
}

const tip = () => $('#tooltip');
function showTip(e, title, rows) {
  const t = tip();
  t.innerHTML = `<div class="tt-title">${esc(title)}</div>${rows.map((r) =>
    `<div class="tt-row"><span>${r.color ? `<i style="background:${r.color}"></i>` : ''}${esc(r.label)}</span><b>${esc(r.value)}</b></div>`).join('')}`;
  t.classList.remove('hidden');
  const pad = 14, w = t.offsetWidth, hgt = t.offsetHeight;
  let x = e.clientX + pad, y = e.clientY + pad;
  if (x + w > window.innerWidth - 8) x = e.clientX - w - pad;
  if (y + hgt > window.innerHeight - 8) y = e.clientY - hgt - pad;
  t.style.left = `${x}px`; t.style.top = `${y}px`;
}
const hideTip = () => tip().classList.add('hidden');

function legendHtml(series) {
  if (series.length < 2) return '';
  return `<div class="legend">${series.map((s, i) => `<span><i class="${s.type === 'line' ? (s.dash ? 'dash' : 'line') : ''}" style="background:${s.color || SERIES[i]};border-color:${s.color || SERIES[i]}"></i>${esc(s.name)}</span>`).join('')}</div>`;
}

function tableHtml(labels, series, fmt) {
  return `<div class="table-wrap" style="margin-top:8px;max-height:260px"><table class="t"><thead><tr><th></th>${series.map((s) => `<th class="num">${esc(s.name)}</th>`).join('')}</tr></thead>
    <tbody>${labels.map((l, i) => `<tr><td>${esc(l)}</td>${series.map((s) => `<td class="num">${s.values[i] === null || s.values[i] === undefined ? '–' : fmt(s.values[i])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function frame(el, { labels, series, height, fmt }) {
  el.innerHTML = `${legendHtml(series)}<div class="chart"></div>
    <div class="table-toggle no-print" role="button" tabindex="0">▸ View as table</div><div class="tbl hidden"></div>`;
  const tog = el.querySelector('.table-toggle'), tbl = el.querySelector('.tbl');
  tog.onclick = () => {
    const open = tbl.classList.toggle('hidden');
    tog.textContent = open ? '▸ View as table' : '▾ Hide table';
    if (!tbl.innerHTML) tbl.innerHTML = tableHtml(labels, series, fmt);
  };
  const box = el.querySelector('.chart');
  const W = Math.max(320, box.clientWidth || el.clientWidth || 600);
  return { box, W, H: height };
}

function svgEl(tag, attrs) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}

// rounded data-end bar (4px radius on the end away from the baseline)
function barPath(x, y0, w, y1, r = 4) {
  const up = y1 < y0;
  const hgt = Math.abs(y1 - y0);
  r = Math.min(r, w / 2, hgt);
  if (hgt < 0.5) return '';
  if (up) return `M${x},${y0}V${y1 + r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + r}V${y0}Z`;
  return `M${x},${y0}V${y1 - r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 - r}V${y0}Z`;
}

function axes(svg, { W, H, m, ticks, y, labels, x, fmt, skipEvery = 1 }) {
  for (const t of ticks) {
    svg.appendChild(svgEl('line', { class: t === 0 ? 'baseline' : 'gridline', x1: m.l, x2: W - m.r, y1: y(t), y2: y(t) }));
    const tx = svgEl('text', { class: 'tick', x: m.l - 8, y: y(t) + 4, 'text-anchor': 'end' });
    tx.textContent = fmt(t);
    svg.appendChild(tx);
  }
  labels.forEach((l, i) => {
    if (i % skipEvery) return;
    const tx = svgEl('text', { class: 'tick', x: x(i), y: H - m.b + 18, 'text-anchor': 'middle' });
    tx.textContent = l;
    svg.appendChild(tx);
  });
}

/** Line chart. series: [{name, values, color, dash}] */
export function lineChart(el, { labels, series, height = 230, fmt = axisFmt, tipFmt = money, onClick }) {
  series = series.map((s, i) => ({ ...s, type: 'line', color: s.color || SERIES[i] }));
  const { box, W, H } = frame(el, { labels, series, height, fmt: tipFmt });
  const m = { l: 56, r: 12, t: 10, b: 28 };
  const all = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
  const ticks = niceTicks(Math.min(0, ...all), Math.max(0, ...all), height < 160 ? 3 : 5);
  const y = (v) => m.t + (H - m.t - m.b) * (1 - (v - ticks[0]) / (ticks[ticks.length - 1] - ticks[0]));
  const step = (W - m.l - m.r) / Math.max(1, labels.length - 1);
  const x = (i) => m.l + i * step;
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img' });
  axes(svg, { W, H, m, ticks, y, labels, x, fmt, skipEvery: W < 480 && labels.length > 8 ? 2 : 1 });
  for (const s of series) {
    let d = '', pen = false;
    s.values.forEach((v, i) => {
      if (v === null || v === undefined) { pen = false; return; }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true;
    });
    svg.appendChild(svgEl('path', { d, fill: 'none', stroke: s.color, 'stroke-width': 2, 'stroke-dasharray': s.dash ? '5 4' : '', 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    // end marker + direct label
    let li = -1; s.values.forEach((v, i) => { if (v !== null && v !== undefined) li = i; });
    if (li >= 0) svg.appendChild(svgEl('circle', { cx: x(li), cy: y(s.values[li]), r: 4, fill: s.color, stroke: 'var(--panel)', 'stroke-width': 2 }));
  }
  const cross = svgEl('line', { class: 'crosshair hidden', y1: m.t, y2: H - m.b, x1: 0, x2: 0, visibility: 'hidden' });
  svg.appendChild(cross);
  const dots = series.map((s) => { const c = svgEl('circle', { r: 4, fill: s.color, stroke: 'var(--panel)', 'stroke-width': 2, visibility: 'hidden' }); svg.appendChild(c); return c; });
  const hit = svgEl('rect', { class: 'hit', x: m.l - step / 2, y: m.t, width: W - m.l - m.r + step, height: H - m.t - m.b });
  svg.appendChild(hit);
  const idxAt = (e) => {
    const r = svg.getBoundingClientRect();
    const px = (e.clientX - r.left) * (W / r.width);
    return Math.max(0, Math.min(labels.length - 1, Math.round((px - m.l) / step)));
  };
  hit.addEventListener('mousemove', (e) => {
    const i = idxAt(e);
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    series.forEach((s, k) => {
      const v = s.values[i];
      if (v === null || v === undefined) { dots[k].setAttribute('visibility', 'hidden'); return; }
      dots[k].setAttribute('cx', x(i)); dots[k].setAttribute('cy', y(v)); dots[k].setAttribute('visibility', 'visible');
    });
    showTip(e, labels[i], series.map((s) => ({ label: s.name, value: s.values[i] === null || s.values[i] === undefined ? '–' : tipFmt(s.values[i]), color: s.color })));
  });
  hit.addEventListener('mouseleave', () => { hideTip(); cross.setAttribute('visibility', 'hidden'); dots.forEach((d) => d.setAttribute('visibility', 'hidden')); });
  if (onClick) hit.addEventListener('click', (e) => { hideTip(); onClick(idxAt(e)); });
  box.appendChild(svg);
}

/** Bar chart (grouped or stacked). series: [{name, values, color}] */
export function barChart(el, { labels, series, height = 230, stacked = false, fmt = axisFmt, tipFmt = money, onClick, overlay }) {
  series = series.map((s, i) => ({ ...s, type: 'bar', color: s.color || SERIES[i] }));
  const legendSeries = overlay ? [...series, { ...overlay, type: 'line' }] : series;
  const { box, W, H } = frame(el, { labels, series: legendSeries, height, fmt: tipFmt });
  el.querySelector('.legend') || (series.length === 1 && overlay && el.insertAdjacentHTML('afterbegin', legendHtml(legendSeries)));
  const m = { l: 56, r: 12, t: 10, b: 28 };
  let lo = 0, hi = 0;
  labels.forEach((_, i) => {
    if (stacked) {
      let p = 0, n = 0;
      series.forEach((s) => { const v = s.values[i] || 0; if (v >= 0) p += v; else n += v; });
      hi = Math.max(hi, p); lo = Math.min(lo, n);
    } else series.forEach((s) => { const v = s.values[i] || 0; hi = Math.max(hi, v); lo = Math.min(lo, v); });
    if (overlay) { const v = overlay.values[i]; if (v !== null && v !== undefined) { hi = Math.max(hi, v); lo = Math.min(lo, v); } }
  });
  const ticks = niceTicks(lo, hi);
  const y = (v) => m.t + (H - m.t - m.b) * (1 - (v - ticks[0]) / (ticks[ticks.length - 1] - ticks[0]));
  const band = (W - m.l - m.r) / labels.length;
  const x = (i) => m.l + band * (i + 0.5);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img' });
  axes(svg, { W, H, m, ticks, y, labels, x, fmt, skipEvery: W < 480 && labels.length > 8 ? 2 : 1 });
  const groupW = Math.min(band * 0.72, stacked ? 30 : 18 * series.length + 2 * (series.length - 1));
  const barW = stacked ? groupW : (groupW - 2 * (series.length - 1)) / series.length;
  const bars = [];
  labels.forEach((_, i) => {
    let pos = 0, neg = 0;
    series.forEach((s, k) => {
      const v = s.values[i] || 0;
      let x0, y0, y1;
      if (stacked) {
        x0 = x(i) - groupW / 2;
        if (v >= 0) { y0 = y(pos) - (pos ? 1 : 0); pos += v; y1 = y(pos); } else { y0 = y(neg) + (neg ? 1 : 0); neg += v; y1 = y(neg); }
      } else {
        x0 = x(i) - groupW / 2 + k * (barW + 2);
        y0 = y(0); y1 = y(v);
      }
      const isTop = stacked ? (v >= 0 ? series.slice(k + 1).every((s2) => (s2.values[i] || 0) <= 0) : series.slice(k + 1).every((s2) => (s2.values[i] || 0) >= 0)) : true;
      const d = isTop ? barPath(x0, y0, barW, y1) : `M${x0},${y0}H${x0 + barW}V${y1}H${x0}Z`;
      if (!d || Math.abs(y1 - y0) < 0.5) return;
      const p = svgEl('path', { d, fill: s.color, class: 'bar' });
      p.dataset.i = i; p.dataset.k = k;
      svg.appendChild(p); bars.push(p);
    });
  });
  if (overlay) {
    let d = '', pen = false;
    overlay.values.forEach((v, i) => { if (v === null || v === undefined) { pen = false; return; } d += `${pen ? 'L' : 'M'}${x(i)},${y(v)}`; pen = true; });
    svg.appendChild(svgEl('path', { d, fill: 'none', stroke: overlay.color || 'var(--s4)', 'stroke-width': 2, 'stroke-dasharray': overlay.dash ? '5 4' : '' }));
    overlay.values.forEach((v, i) => { if (v !== null && v !== undefined) svg.appendChild(svgEl('circle', { cx: x(i), cy: y(v), r: 3, fill: overlay.color || 'var(--s4)' })); });
  }
  // hit bands per category
  labels.forEach((l, i) => {
    const r = svgEl('rect', { class: 'hit', x: m.l + band * i, y: m.t, width: band, height: H - m.t - m.b });
    r.addEventListener('mousemove', (e) => {
      bars.forEach((b) => b.classList.toggle('dimmed', +b.dataset.i !== i));
      const rows = series.map((s) => ({ label: s.name, value: tipFmt(s.values[i] || 0), color: s.color }));
      if (overlay) rows.push({ label: overlay.name, value: overlay.values[i] === null || overlay.values[i] === undefined ? '–' : tipFmt(overlay.values[i]), color: overlay.color || 'var(--s4)' });
      if (stacked && series.length > 1) rows.push({ label: 'Total', value: tipFmt(series.reduce((a, s) => a + (s.values[i] || 0), 0)) });
      showTip(e, l, rows);
    });
    r.addEventListener('mouseleave', () => { hideTip(); bars.forEach((b) => b.classList.remove('dimmed')); });
    if (onClick) r.addEventListener('click', () => { hideTip(); onClick(i); });
    svg.appendChild(r);
  });
  box.appendChild(svg);
}

/** Donut with side list. items: [{label, value, color}] */
export function donutChart(el, { items, fmt = money, centerLabel = 'Total', onClick, size = 170 }) {
  items = items.filter((x) => x.value > 0).map((x, i) => ({ ...x, color: x.color || SERIES[i % SERIES.length] }));
  if (items.length > 8) {
    const rest = items.slice(7);
    items = items.slice(0, 7).concat([{ label: 'Other', value: rest.reduce((a, b) => a + b.value, 0), color: 'var(--text-3)', children: rest }]);
  }
  const total = items.reduce((a, b) => a + b.value, 0) || 1;
  el.innerHTML = `<div class="donut-wrap"><div class="chart"></div><div class="donut-list">${items.map((x, i) =>
    `<div data-i="${i}"><i style="background:${x.color}"></i><span>${esc(x.label)}</span><b class="num">${fmt(x.value)}</b><span class="dim num">${(x.value / total * 100).toFixed(1)}%</span></div>`).join('')}</div></div>`;
  const box = el.querySelector('.chart');
  const S = size, R = S / 2 - 4, r = R * 0.62, c = S / 2;
  const svg = svgEl('svg', { viewBox: `0 0 ${S} ${S}`, width: S, height: S, role: 'img' });
  let a0 = -Math.PI / 2;
  const slices = [];
  items.forEach((x, i) => {
    const a1 = a0 + (x.value / total) * Math.PI * 2;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const p = (rad, ang) => `${c + rad * Math.cos(ang)},${c + rad * Math.sin(ang)}`;
    const d = items.length === 1
      ? `M${c - R},${c}A${R},${R} 0 1 1 ${c + R},${c}A${R},${R} 0 1 1 ${c - R},${c}M${c - r},${c}A${r},${r} 0 1 0 ${c + r},${c}A${r},${r} 0 1 0 ${c - r},${c}Z`
      : `M${p(R, a0)}A${R},${R} 0 ${large} 1 ${p(R, a1)}L${p(r, a1)}A${r},${r} 0 ${large} 0 ${p(r, a0)}Z`;
    const path = svgEl('path', { d, fill: x.color, class: 'slice', 'fill-rule': 'evenodd' });
    path.addEventListener('mousemove', (e) => {
      slices.forEach((s, k) => s.classList.toggle('dimmed', k !== i));
      showTip(e, x.label, [{ label: 'Amount', value: fmt(x.value) }, { label: 'Share', value: `${(x.value / total * 100).toFixed(1)}%` }]);
    });
    path.addEventListener('mouseleave', () => { hideTip(); slices.forEach((s) => s.classList.remove('dimmed')); });
    if (onClick) path.addEventListener('click', () => { hideTip(); onClick(x); });
    svg.appendChild(path); slices.push(path);
    a0 = a1;
  });
  const t1 = svgEl('text', { x: c, y: c - 2, 'text-anchor': 'middle', fill: 'var(--text)', 'font-size': 14, 'font-weight': 700 });
  t1.textContent = axisFmt(total);
  const t2 = svgEl('text', { x: c, y: c + 15, 'text-anchor': 'middle', fill: 'var(--text-3)', 'font-size': 10.5 });
  t2.textContent = centerLabel;
  svg.append(t1, t2);
  box.appendChild(svg);
  el.querySelectorAll('.donut-list [data-i]').forEach((row) => {
    const i = +row.dataset.i;
    row.addEventListener('mouseenter', () => slices.forEach((s, k) => s.classList.toggle('dimmed', k !== i)));
    row.addEventListener('mouseleave', () => slices.forEach((s) => s.classList.remove('dimmed')));
    if (onClick) row.addEventListener('click', () => onClick(items[i]));
  });
}

/** Tiny sparkline svg string. */
export function sparkline(values, color = 'var(--s1)') {
  const v = values.map((x) => x ?? null);
  const nums = v.filter((x) => x !== null);
  if (nums.length < 2) return '';
  const W = 200, H = 30, lo = Math.min(...nums), hi = Math.max(...nums), span = hi - lo || 1;
  let d = '', pen = false, last = null;
  v.forEach((x, i) => {
    if (x === null) { pen = false; return; }
    const px = (i / (v.length - 1)) * (W - 4) + 2, py = H - 3 - ((x - lo) / span) * (H - 6);
    d += `${pen ? 'L' : 'M'}${px.toFixed(1)},${py.toFixed(1)}`; pen = true; last = [px, py];
  });
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><path d="${d}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>${last ? `<circle cx="${last[0]}" cy="${last[1]}" r="2.5" fill="${color}"/>` : ''}</svg>`;
}
