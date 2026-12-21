// Análisis manual: los dos informes de cada estrategia, uno al lado del otro.
//
// La pantalla no calcula nada de las cifras: pinta lo que el .htm de MT5 dice,
// que es lo que el usuario ve si abre el informe. Lo único que se construye
// aquí es la curva, porque el informe no la publica como serie.
const params = new URLSearchParams(location.search);
const nodeId = params.get('node') || '';
const checkId = params.get('check') || '';

const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
}[c]));

let analysis = null;
let selected = 0;

function toast(message, error = false) {
  const element = document.querySelector('#toast');
  element.textContent = message;
  element.className = error ? 'show error' : 'show';
  setTimeout(() => { element.className = ''; }, 4000);
}

async function jsonResponse(response) {
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; }
  catch (_error) { throw new Error(`Respuesta no válida (HTTP ${response.status})`); }
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

// --- Las cifras -----------------------------------------------------------
// MT5 escribe «39.51 (3.71%)» en la reducción y «40 (87.50%)» en otras: el
// número que se compara es el primero, y el resto se conserva tal cual para
// no perder el porcentaje que el informe da.
function numberOf(value) {
  const match = String(value ?? '').replace(/\s/g, '').match(/-?\d+(?:\.\d+)?/);
  return match ? Number(match[0]) : null;
}

// Subir no es mejorar en todas: en la reducción máxima, más es peor, y el
// número de operaciones no es ni mejor ni peor, sólo distinto.
const BETTER_WHEN_UP = new Set(['Beneficio Neto', 'Beneficio Bruto']);
const BETTER_WHEN_DOWN = new Set(['Reducción máxima del balance']);

function difference(key, left, right) {
  const a = numberOf(left);
  const b = numberOf(right);
  if (a === null || b === null) return {text: '—', tone: ''};
  const delta = Math.round((b - a) * 100) / 100;
  if (!delta) return {text: 'igual', tone: ''};
  const text = `${delta > 0 ? '+' : ''}${delta.toLocaleString('es-ES')}`;
  const up = delta > 0;
  if (BETTER_WHEN_UP.has(key)) return {text, tone: up ? 'better' : 'worse'};
  if (BETTER_WHEN_DOWN.has(key)) return {text, tone: up ? 'worse' : 'better'};
  return {text, tone: ''};
}

function metricRows(strategy) {
  const keys = analysis.metric_keys || [];
  const ohlc = strategy.models.ohlc || {};
  const tick = strategy.models.tick || {};
  return keys.map(key => {
    const left = ohlc.available ? ohlc.metrics[key] : '';
    const right = tick.available ? tick.metrics[key] : '';
    const delta = ohlc.available && tick.available ? difference(key, left, right) : {text: '—', tone: ''};
    return `<tr><td>${esc(key)}</td><td>${esc(left || '—')}</td><td>${esc(right || '—')}</td>`
      + `<td class="manual-analysis-delta ${delta.tone}">${esc(delta.text)}</td></tr>`;
  }).join('');
}

// --- El valle del periodo contra el top 3 del histórico --------------------
// Las cuentas las hace el manager (`manual_check_valleys.py`): aquí sólo se
// pinta qué valles del histórico supera cada corrida.
const MODEL_LABELS = {ohlc: 'OHLC M1', tick: 'Tick a tick'};
const ORDINALS = ['1.º', '2.º', '3.º'];

function money(value) {
  return Number(value).toLocaleString('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function valleyDates(valley) {
  const day = text => (text ? new Date(text).toLocaleDateString('es-ES') : '');
  const end = valley.recovered_at ? `recuperado ${day(valley.recovered_at)}` : 'sin recuperar';
  return valley.started_at ? `${day(valley.started_at)} → fondo ${day(valley.trough_at)} · ${end}` : '';
}

function valleyVerdict(valley) {
  const beaten = (valley.exceeds || [])
    .map((exceeded, index) => (exceeded ? ORDINALS[index] : null)).filter(Boolean);
  if (!beaten.length) return {text: 'No supera ninguno', tone: 'better'};
  if (valley.position === 1) return {text: 'Supera los tres: el más hondo de su historia', tone: 'worse'};
  return {text: `Supera el ${beaten.join(' y el ')} · quedaría ${ORDINALS[valley.position - 1]}`, tone: 'worse'};
}

function valleyRow(model, data, history) {
  const label = MODEL_LABELS[model] || model;
  if (!data?.available) return `<tr><td>${esc(label)}</td><td colspan="5">Sin informe de esta corrida.</td></tr>`;
  const valley = data.valley || {};
  const own = `<td>${esc(money(valley.depth || 0))}<small>${esc(valleyDates(valley))}</small></td>`;
  if (!history?.available) return `<tr><td>${esc(label)}</td>${own}<td colspan="4">—</td></tr>`;
  const cells = ORDINALS.map((_ordinal, index) => {
    const value = (valley.historical || [])[index];
    if (value === undefined) return '<td>—</td>';
    const tone = valley.exceeds[index] ? 'worse' : '';
    return `<td class="manual-analysis-delta ${tone}">${esc(money(value))}</td>`;
  }).join('');
  const verdict = valleyVerdict(valley);
  return `<tr><td>${esc(label)}</td>${own}${cells}`
    + `<td class="manual-analysis-delta ${verdict.tone}">${esc(verdict.text)}</td></tr>`;
}

function renderValleys(strategy) {
  const history = strategy?.history_valleys;
  const note = document.querySelector('#strategy-valleys-note');
  document.querySelector('#strategy-valleys').innerHTML = strategy
    ? ['ohlc', 'tick'].map(model => valleyRow(model, strategy.models[model], history)).join('')
    : '<tr><td colspan="6">Sin datos.</td></tr>';
  if (!history) note.textContent = 'El histórico no se ha leído para esta comprobación.';
  else if (!history.available) note.textContent = `Sin top 3 histórico: ${history.reason}.`;
  else note.textContent = `Histórico llevado al volumen operado, ${history.lot} lotes: ${(history.reports || []).join(' + ')}.`;
}

function exceedsHistory(strategy) {
  return Object.values(strategy.models || {}).some(model => model?.valley?.exceeds_any);
}

// --- La curva -------------------------------------------------------------
function points(curve) {
  return (curve || []).map(point => ({time: new Date(point.time).getTime(), value: Number(point.value)}))
    .filter(point => Number.isFinite(point.time));
}

function bounds(series) {
  const all = series.flat();
  const times = all.map(point => point.time);
  const values = [0, ...all.map(point => point.value)];
  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const padding = Math.max(1, (maxValue - minValue) * 0.12);
  return {
    minTime: Math.min(...times), maxTime: Math.max(...times),
    minValue: minValue - padding, maxValue: maxValue + padding,
  };
}

function curvePoints(series, box) {
  const x = time => 58 + (time - box.minTime) / Math.max(1, box.maxTime - box.minTime) * 820;
  const y = value => 22 + (box.maxValue - value) / Math.max(1, box.maxValue - box.minValue) * 260;
  return [{time: box.minTime, value: 0}, ...series]
    .map(point => `${x(point.time).toFixed(1)},${y(point.value).toFixed(1)}`).join(' ');
}

function grid(box) {
  return [0, 1, 2, 3, 4].map(index => {
    const y = 22 + index * 65;
    const value = box.maxValue - index / 4 * (box.maxValue - box.minValue);
    return `<line class="audit-analysis-grid" x1="58" y1="${y}" x2="878" y2="${y}"/>`
      + `<text class="audit-analysis-axis" x="50" y="${y + 4}" text-anchor="end">`
      + `${esc(value.toLocaleString('es-ES', {maximumFractionDigits: 2}))}</text>`;
  }).join('');
}

function legend() {
  const entries = [['demo', 'OHLC M1'], ['real', 'Tick a tick']];
  let x = 72;
  return entries.map(([tone, label]) => {
    const dot = `<circle class="audit-analysis-dot ${tone}" cx="${x}" cy="312" r="5"/>`;
    const text = `<text class="audit-analysis-legend" x="${x + 12}" y="316">${esc(label)}</text>`;
    x += 28 + label.length * 7.2;
    return dot + text;
  }).join('');
}

function dateLabel(time) {
  return Number.isFinite(time) ? new Date(time).toLocaleDateString('es-ES') : '';
}

function renderChart(strategy) {
  const target = document.querySelector('#analysis-chart');
  const ohlc = points(strategy?.models?.ohlc?.curve);
  const tick = points(strategy?.models?.tick?.curve);
  if (!ohlc.length && !tick.length) {
    target.innerHTML = '<p class="audit-analysis-empty">Esta estrategia no dejó operaciones cerradas que dibujar.</p>';
    return;
  }
  const box = bounds([ohlc, tick]);
  const zeroY = 22 + (box.maxValue / Math.max(1e-9, box.maxValue - box.minValue)) * 260;
  target.innerHTML = `<svg viewBox="0 0 930 330" role="img"><title>PnL acumulado con los dos tipos de datos</title>`
    + `${grid(box)}<line class="audit-analysis-zero" x1="58" y1="${zeroY}" x2="878" y2="${zeroY}"/>`
    + (ohlc.length ? `<polyline class="audit-analysis-line demo" points="${curvePoints(ohlc, box)}"/>` : '')
    + (tick.length ? `<polyline class="audit-analysis-line real" points="${curvePoints(tick, box)}"/>` : '')
    + `${legend()}<text class="audit-analysis-axis" x="58" y="300">${esc(dateLabel(box.minTime))}</text>`
    + `<text class="audit-analysis-axis" x="878" y="300" text-anchor="end">${esc(dateLabel(box.maxTime))}</text></svg>`;
}

// --- Exportar y excluir, estrategia a estrategia ----------------------------
// `exclusion_reason.js` pide un `postManager` global: es el mismo diálogo de
// motivo, familiares y portafolios compartidos que usa el detalle, para que
// excluir desde aquí escriba lo mismo en la memoria del agente.
async function postManager(action, payload) {
  return jsonResponse(await fetch(
    `/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/${action}`,
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)},
  ));
}

function strategySetPath(strategy) {
  return strategy.set_path || strategy.identity || strategy.set_name;
}

function strategyActions(strategy) {
  const exclusion = strategy.exclusion || {};
  const chip = exclusion.excluded
    ? `<small class="member-excluded-chip">Excluida · ${esc(exclusion.reason_label || exclusionReasonLabel(exclusion.reason_code))}`
      + `${exclusion.excluded_since ? ` · ${esc(exclusion.excluded_since.split('-').reverse().join('/'))}` : ''}</small>`
    : '';
  const toggle = exclusion.excluded
    ? '<button type="button" class="secondary table-action" data-strategy-action="reinstate">Reintegrar</button>'
    : '<button type="button" class="danger table-action" data-strategy-action="exclude">Excluir</button>';
  return `<div class="manual-analysis-actions">${chip}`
    + '<button type="button" class="secondary table-action" data-strategy-action="export"'
    + ' title="El .set con el que corrió la comprobación y los informes OHLC M1 y tick a tick, con sus gráficas">'
    + 'Exportar set e informes</button>'
    + `${toggle}</div>`;
}

async function exportStrategy(strategy) {
  const response = await fetch(
    `/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-check-strategy-download`,
    {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({check_id: strategy.check_id || analysis.check_id, report_stem: strategy.key}),
    },
  );
  if (!response.ok) await jsonResponse(response);
  const disposition = response.headers.get('Content-Disposition') || '';
  const link = document.createElement('a');
  link.href = URL.createObjectURL(await response.blob());
  link.download = disposition.match(/filename="?([^";]+)"?/i)?.[1] || `${strategy.key}.zip`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
  const missing = Number(response.headers.get('X-Missing-Sets') || 0);
  toast(missing ? 'Exportados los informes; el .set de la comprobación ya no está en el agente.'
    : `Exportados el set y los informes de ${strategy.symbol} ${strategy.timeframe}.`, Boolean(missing));
}

// Si la estrategia sigue en el portafolio, la exclusión se apunta a él como en
// el detalle; si el portafolio ya no la tiene, sale del pool del bróker.
async function excludeFromAnalysis(strategy) {
  const setPath = strategySetPath(strategy);
  const setName = shortSetName(setPath.split(/[\\/]/).pop());
  const portfolioId = strategy.in_portfolio ? analysis.portfolio_id : null;
  const plan = await planExclusion({
    setPath, setName, title: `Excluir ${setName}`, portfolioId,
    detail: portfolioId
      ? `${setName} se pondrá en cuarentena. El portafolio #${portfolioId} no se modifica: sigue guardado con esta estrategia.`
      : `${setName} dejará de participar en futuras generaciones de este bróker.`,
  });
  if (!plan) return false;
  await runExclusion(plan, {scope: analysis.scope, set_path: setPath, portfolio_id: portfolioId, reason_code: plan.reasonCode});
  const verdict = plan.reasonCode === 'manual' ? '' : ` · ${exclusionReasonLabel(plan.reasonCode)}`;
  toast(`${setName} excluida.` + verdict + exclusionCountNote(plan));
  return true;
}

async function strategyAction(kind, button) {
  const strategy = (analysis.strategies || [])[selected];
  if (!strategy) return;
  button.disabled = true;
  try {
    if (kind === 'export') await exportStrategy(strategy);
    const changed = kind === 'exclude' ? await excludeFromAnalysis(strategy)
      : kind === 'reinstate' ? await reinstateMember({...strategy.exclusion, set_name: strategySetPath(strategy).split(/[\\/]/).pop()})
      : false;
    if (changed) await load({keepSelection: true});
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

// --- La pantalla ----------------------------------------------------------
// Relanzar sólo las que faltaban parte una comprobación en dos carpetas: la
// pantalla las junta, y cada estrategia dice de cuál salió si no es la pedida.
function fromEarlierCheck(strategy) {
  return strategy.check_id && strategy.check_id !== analysis.check_id
    ? ` · de ${strategy.check_id}` : '';
}

function strategyButton(strategy, index) {
  const missing = (strategy.exclusion?.excluded ? ' · excluida' : '')
    + (strategy.comparable ? '' : ' · falta un tipo de datos')
    + (exceedsHistory(strategy) ? ' · valle por encima del histórico' : '');
  const classes = [index === selected ? 'active' : '', strategy.exclusion?.excluded ? 'excluded' : '']
    .filter(Boolean).join(' ');
  return `<button type="button" data-index="${index}" class="${classes}">`
    + `<strong>${esc(strategy.symbol || strategy.set_name)} ${esc(strategy.timeframe)}</strong>`
    + `<small>${esc(strategy.set_name)}${esc(missing)}</small></button>`;
}

function renderStrategy() {
  const strategy = (analysis.strategies || [])[selected];
  const heading = document.querySelector('#strategy-heading');
  // En rojo si ya está excluida, igual que el miembro en el detalle del portafolio.
  heading.classList.toggle('excluded', Boolean(strategy?.exclusion?.excluded));
  document.querySelector('#chart-heading').textContent = strategy
    ? `${strategy.symbol || strategy.set_name} ${strategy.timeframe}`.trim()
    : 'Estrategia seleccionada';
  if (!strategy) {
    heading.innerHTML = '<p>Esta comprobación no tiene estrategias.</p>';
    document.querySelector('#strategy-metrics').innerHTML = '<tr><td colspan="4">Sin datos.</td></tr>';
    renderValleys(null);
    renderChart(null);
    return;
  }
  const closed = ['ohlc', 'tick']
    .filter(model => strategy.models[model]?.available)
    .map(model => `${model === 'ohlc' ? 'OHLC M1' : 'Tick a tick'}: ${strategy.models[model].closed_trades} cerradas`)
    .join(' · ') || 'Sin informes';
  heading.innerHTML = `<div><strong>${esc(strategy.symbol)} ${esc(strategy.timeframe)}</strong>`
    + `<p>${esc(strategy.set_name)}${esc(fromEarlierCheck(strategy))}</p></div>`
    + `<div class="manual-analysis-side"><span class="badge idle">${esc(closed)}</span>${strategyActions(strategy)}</div>`;
  document.querySelector('#strategy-metrics').innerHTML = metricRows(strategy);
  renderValleys(strategy);
  renderChart(strategy);
}

function render() {
  const strategies = analysis.strategies || [];
  document.querySelector('#analysis-title').textContent =
    `Portafolio #${analysis.portfolio_id} · comprobación manual`;
  document.querySelector('#analysis-subtitle').textContent =
    `${strategies.length} estrategia(s) · ${analysis.from_date} — ${analysis.to_date}`
    + ` · lote ${analysis.lot} · OHLC M1 frente a tick a tick`;
  document.querySelector('#analysis-count').textContent = `${strategies.length} ESTRATEGIAS`;
  document.querySelector('#analysis-period').textContent = (analysis.check_ids || [analysis.check_id]).join(' + ');
  document.querySelector('#strategy-list').innerHTML = strategies.map(strategyButton).join('');
  renderStrategy();
}

// Tras excluir se vuelve a leer, pero sin saltar a la primera estrategia.
async function load({keepSelection = false} = {}) {
  const button = document.querySelector('#analysis-refresh');
  button.disabled = true;
  try {
    analysis = await jsonResponse(await fetch(
      `/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-check-analysis`,
      {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({check_id: checkId}),
      },
    ));
    if (!keepSelection || selected >= (analysis.strategies || []).length) selected = 0;
    render();
    document.querySelector('#analysis-back').href =
      `/portfolios.html?node=${encodeURIComponent(nodeId)}`;
  } catch (error) {
    document.querySelector('#analysis-title').textContent = 'No se pudo abrir el análisis';
    document.querySelector('#analysis-subtitle').textContent = error.message;
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

document.querySelector('#strategy-list').addEventListener('click', event => {
  const button = event.target.closest('button[data-index]');
  if (!button) return;
  selected = Number(button.dataset.index);
  document.querySelectorAll('#strategy-list button').forEach(item => {
    item.classList.toggle('active', item === button);
  });
  renderStrategy();
});
document.querySelector('#strategy-heading').addEventListener('click', event => {
  const button = event.target.closest('button[data-strategy-action]');
  if (button) strategyAction(button.dataset.strategyAction, button);
});
document.querySelector('#analysis-refresh').addEventListener('click', () => load());
load();
