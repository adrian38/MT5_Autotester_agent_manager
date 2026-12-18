const params = new URLSearchParams(location.search);
const nodeId = params.get('node') || '';
const auditId = params.get('audit') || '';
const modeLabels = {aggressive: 'Agresivo', balanced: 'Moderado', conservative: 'Conservador'};
const viewLotsUrl = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/view-lots`;
const reviewsUrl = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/reviewed-strategies`;
const unpairedReviewsUrl = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/reviewed-unpaired-tester`;
const degradationReviewsUrl = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/reviewed-degradation-strategies`;
let strategyRows = [];
let reproductionRows = [];
let excludedStrategies = new Map();
let portfolioAlias = '';
let strategySummaries = {};
let chartContext = {currency: 'EUR', window: []};
let portfolioValleys = null;
let lotOverrides = {};
let reviews = {};
let unpairedReviews = {};
let degradationReport = null;
let currentResult = null;
let reconciliationUploads = {};
let pairSources = {};
const VALIDATED_LABELS = {
  real: 'Cuadre · cierre real',
  'unpaired-review': 'Cuadre · tester sin pareja',
};
const validatedRows = new Map();

function setValidatedRows(kind, rows) {
  validatedRows.set(kind, rows);
  const contents = Object.entries(VALIDATED_LABELS).flatMap(([attribute, label]) => (
    (validatedRows.get(attribute) || []).map(({key, title, detail, verdict, mark, resolution}) => `<tr>
      <td>${label}</td>
      <th scope="row"><strong>${escapeHtml(title)}</strong><small>${escapeHtml(detail)}</small></th>
      <td>${escapeHtml(verdict)}</td>
      <td>${escapeHtml(reviewDate(mark?.at) || '—')}</td>
      <td class="audit-analysis-review">${mark ? `<label><input type="checkbox" data-${attribute}="${escapeHtml(key)}" checked><span>Validada</span></label>`
        : `<small>${escapeHtml(resolution || 'Excel de enlaces')}</small>`}</td>
    </tr>`)
  ));
  document.querySelector('#validated-body').innerHTML = contents.length
    ? contents.join('')
    : '<tr><td colspan="5" class="audit-analysis-empty">No hay filas validadas ni resueltas.</td></tr>';
  document.querySelector('#validated-count').textContent = String(contents.length);
}

// El escalado aplicado se guarda en el perfil del uso, no en este navegador.
// Sigue sin reanalizar nada y sigue sin tocar los lotes con los que se auditó,
// que son los de la pantalla de configuración; pero la portada y ésta tienen
// que coincidir desde cualquier dispositivo: guardado en el navegador, el
// móvil enseñaba la comparación en bruto y el escritorio la reconciliada.
async function readOverrides() {
  try {
    const data = await jsonResponse(await fetch(viewLotsUrl, {cache: 'no-store'}));
    const stored = data.view_lot_overrides;
    return stored && typeof stored === 'object' ? stored : {};
  } catch (_error) { return {}; }
}

async function writeOverrides(value) {
  await jsonResponse(await fetch(viewLotsUrl, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({view_lot_overrides: value}),
  }));
}

// Lo mismo con lo ya revisado, y por lo mismo: la portada esconde lo validado
// y tiene que esconderlo mires desde donde mires. Aquí no cambia nada de lo
// que la tabla enseña; lo que cambia es qué sigue pidiendo atención fuera.
async function readReviews() {
  try {
    const data = await jsonResponse(await fetch(reviewsUrl, {cache: 'no-store'}));
    const stored = data.reviewed_strategies;
    return stored && typeof stored === 'object' ? stored : {};
  } catch (_error) { return {}; }
}

// Y lo mismo con las ejecutadas en demo que se quedaron sin real. Su marca va
// por operacion y no por estrategia, asi que es otro campo del perfil; el sitio
// y el motivo son los mismos: la portada tiene que contar lo mismo que esta
// pantalla desde cualquier dispositivo.
async function readUnpairedReviews() {
  try {
    const data = await jsonResponse(await fetch(unpairedReviewsUrl, {cache: 'no-store'}));
    const stored = data.reviewed_unpaired_tester;
    return stored && typeof stored === 'object' ? stored : {};
  } catch (_error) { return {}; }
}

function overrideFor(strategy, side) {
  return LiveAuditReproduction.overrideFor(lotOverrides, strategy, side);
}

function autolotMode() {
  return LiveAuditReproduction.autolotMode(lotOverrides);
}

function testerMode() {
  return LiveAuditReproduction.testerMode(lotOverrides);
}

// Qué curva se mueve, si es que se mueve alguna: la de la columna que **no**
// manda. Sin columna marcada no se mueve ninguna y cada parte se dibuja con el
// lote que ejecutó.
function scaledSide() {
  return LiveAuditReproduction.scaledSide(lotOverrides);
}

// La cuenta real lleva la batuta. Si la operación tiene pareja —cerrada o
// todavía abierta— el lote al que hay que llevar la demo es el que la cuenta
// **ejecutó**, no el que el autolote calculó: el objetivo de la pantalla es
// comparar las dos curvas al mismo tamaño, y el cálculo teórico mete en medio
// la propia desviación que la auditoría está midiendo. En la auditoría 148 de
// RoboForex 65 de 94 operaciones ejecutaron un lote distinto del calculado.
// Si esa demo no tiene pareja, usa el lote real observado más próximo de la
// misma estrategia. Después sí usa el autolote o tramo de esa apertura; si
// tampoco existe, conserva su lote del tester.
function scaleTarget(row, timeline) {
  return LiveAuditReproduction.scaleTarget(row, timeline);
}

function autolotLots(group) {
  return observedLots(group.demo.map(trade => ({volume: trade.scale_volume})));
}

function autolotTrades(group) {
  return group.demo.filter(trade => Number(trade.scale_volume) > 0).length;
}

// Lo mismo, pero del lado que de verdad se está moviendo. `autolotLots` mira
// siempre la demo porque describe el botón de autolote, que sólo va en ese
// sentido; estas dos siguen a la casilla marcada.
function scaledTradesOf(group) {
  const side = scaledSide();
  if (!side) return [];
  return side === 'demo' ? group.demo : groupRealTrades(group);
}

function scaledLots(group) {
  return observedLots(scaledTradesOf(group).map(trade => ({volume: trade.scale_volume})));
}

function scaledTrades(group) {
  return scaledTradesOf(group).filter(trade => Number(trade.scale_volume) > 0).length;
}

function scaledBySource(group, source) {
  return group.demo.filter(trade => trade.scale_source === source).length;
}

// Con el autolote cada apertura puede tener su propio lote, así que enumerarlos
// todos llenaría el aviso con cien números. Por encima de tres se resume con el
// recorrido, que es lo que de verdad se quiere ver: cuánto llegó a crecer.
function lotList(lots) {
  if (!lots.length) return '—';
  if (lots.length <= 3) return lots.map(lot => number(lot, 8)).join(' · ');
  return `${number(lots[0], 8)} — ${number(lots[lots.length - 1], 8)} (${lots.length} lotes)`;
}

// Se reescala operación a operación por su propio volumen, no por un lote único
// de la estrategia: si una estrategia operó varios volúmenes, un factor común
// daría un PnL que nunca existió.
function scaledProfit(trade, lot) {
  return LiveAuditReproduction.scaledProfit(trade, lot);
}

function sideSeries(trades, strategy, side) {
  return LiveAuditReproduction.sideSeries(trades, strategy, side, lotOverrides);
}

// La tabla del histórico vive en su propio script y lee `lotOverrides` cuando
// pinta. Quien cambia la casilla tiene que avisarla, o las dos tablas darían
// dos respuestas distintas a la misma pregunta hasta recargar la página.
function renderHistoryTable() {
  if (window.LiveAuditHistory) window.LiveAuditHistory.render();
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
  })[character]);
}

function number(value, digits = 2) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString('es-ES', {maximumFractionDigits: digits}) : '—';
}

function money(value, currency, maximumFractionDigits = 2) {
  const parsed = Number(value || 0);
  try {
    return parsed.toLocaleString('es-ES', {
      style: 'currency', currency: currency || 'EUR', maximumFractionDigits,
    });
  }
  catch (_error) { return `${number(parsed)} ${currency || ''}`.trim(); }
}

function dateLabel(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '—') : date.toLocaleDateString('es-ES');
}

// El periodo que abarca lo que se está mirando, en palabras. Un «11 días
// auditados» no dice cuáles: dos series del mismo tamaño pueden ser de
// meses distintos, y la de hace medio año no decide sobre hoy.
function spanLabel(since, until) {
  const first = new Date(since || '');
  const last = new Date(until || '');
  if (Number.isNaN(first.getTime()) || Number.isNaN(last.getTime())) return '';
  const from = first.toLocaleDateString('es-ES');
  const to = last.toLocaleDateString('es-ES');
  return from === to ? `el ${from}` : `del ${from} al ${to}`;
}

function dateTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '—') : date.toLocaleString('es-ES');
}

async function jsonResponse(response) {
  const text = await response.text();
  let value;
  try { value = text ? JSON.parse(text) : {}; }
  catch (_error) { throw new Error(`Respuesta no válida del manager (HTTP ${response.status}).`); }
  if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
  return value;
}

function comparisonRows(result) {
  return LiveAuditReproduction.comparisonRows(result.comparison_detail || {});
}

function testerPairKey(tester) {
  return [tester.strategy, tester.symbol, tester.side, tester.open_time, tester.close_time]
    .map(value => String(value || '')).join('|');
}

function showAnalysisError(message) {
  const element = document.querySelector('#analysis-error');
  element.textContent = message;
  element.hidden = !message;
}

function unmatchedRows(result) {
  return LiveAuditReproduction.unmatchedRows(result.comparison_detail || {});
}

// El filtro de lote del portafolio descarta cierres reales antes de comparar:
// no son «sin pareja», es que nunca entraron. Antes desaparecían sin dejar
// rastro; son dinero que la cuenta movió y el Excel tiene que poder reclamarlas.
function discardedRows(result) {
  return LiveAuditReproduction.discardedRows(result.comparison_detail || {});
}

function unaccountedRows(result) {
  return LiveAuditReproduction.unaccountedRows(result.comparison_detail || {});
}

// Tres destinos para una real que el tester no reclamó, y el Excel de
// atribución decide cuál:
//   - atribuida: es de esa estrategia, suma en su real y en la curva;
//   - excluida: el usuario dijo que no es del portafolio, sale de todo;
//   - sin decir nada: sigue en la curva, porque es dinero que la cuenta movió,
//     y queda pendiente de investigar.
function attributionOf(row) {
  const value = row.attribution || null;
  if (!value) return {state: 'pending', strategy: '', reason: ''};
  return {
    state: value.excluded ? 'excluded' : 'attributed',
    strategy: String(value.strategy || ''),
    reason: String(value.reason || ''),
  };
}

// Omitir las reales sin pareja falsearía la ganancia de la cuenta: son dinero
// que la cuenta movió aunque ningún resultado del tester las reclame. Sólo se
// van las que el usuario marcó como ajenas al portafolio.
function unmatchedReals(result) {
  // Las descartadas por lote no entran en la curva Real mientras nadie las
  // reclame: el filtro ya dijo que no son del portafolio. Si el Excel las
  // atribuye, son de una estrategia y vuelven.
  return unaccountedRows(result)
    .filter(row => row.status !== 'discarded' || attributionOf(row).state === 'attributed')
    .filter(row => attributionOf(row).state !== 'excluded')
    .map(row => ({close_time: row.real.close_time, profit: Number(row.real.profit || 0)}));
}

// Si la real sigue abierta, su pareja del tester sólo cerró porque se acabó el
// rango del backtest: ese PnL es un artefacto del corte, no un resultado que la
// estrategia decidiera. Comparar una curva que lo incluye contra otra que no
// puede incluirlo mide el corte, no la reproducción. Las cinco de la auditoría
// 148 de RoboForex cierran todas a las 2026-10-09T23:55 y suman -124,88 € sobre
// 202,25 € de Demo. Fuera de las dos curvas: el recuento y el importe quedan en
// el resumen, que es donde informan sin falsear ninguna curva.
function splitPending(series) {
  return {
    settled: series.filter(point => !point.pending_real),
    pending: series.filter(point => point.pending_real),
  };
}

function globalTrades(result, groups) {
  const {settled: demo, pending} = splitPending(
    groups.flatMap(group => sideSeries(group.demo, group.strategy, 'demo')),
  );
  const paired = groups.flatMap(group => sideSeries(group.real, group.strategy, 'real'));
  const extras = unmatchedReals(result);
  return {
    demo, pending, real: [...paired, ...extras],
    paired: paired.length, extras: extras.length,
  };
}

function cumulativeSeries(trades) {
  let total = 0;
  return [...trades].filter(trade => trade?.close_time).sort((a, b) => (
    new Date(a.close_time) - new Date(b.close_time)
  )).map(trade => {
    total += Number(trade.profit || 0);
    return {time: new Date(trade.close_time).getTime(), value: total};
  }).filter(point => Number.isFinite(point.time));
}

// Se agrupa por `strategy`, que es la identidad que usa el auditor, y no por
// `strategy_set`: dos estrategias pueden compartir el nombre del `.set` y se
// fundirían en una sola fila, escondiendo la que peor reproduce.
function strategyGroups(result) {
  const quality = strategyQuality(result);
  return LiveAuditReproduction.strategyGroups(result.comparison_detail || {}).map(group => ({
    ...group, quality: quality.get(group.strategy) || null,
    demoLots: observedLots(group.demo),
    realLots: observedLots([...group.real, ...group.attributed]),
  })).sort((a, b) => `${a.symbol} ${a.label}`.localeCompare(`${b.symbol} ${b.label}`, 'es'));
}

function groupRealTrades(group) {
  return [...group.real, ...group.attributed];
}

function observedLots(trades) {
  const volumes = trades.map(trade => Number(trade.volume))
    .filter(volume => Number.isFinite(volume) && volume > 0);
  return [...new Set(volumes)].sort((a, b) => a - b);
}

function curvePoints(series, bounds) {
  const width = 820;
  const height = 260;
  const x = time => 58 + (time - bounds.minTime) / Math.max(1, bounds.maxTime - bounds.minTime) * width;
  const y = value => 22 + (bounds.maxValue - value) / Math.max(1, bounds.maxValue - bounds.minValue) * height;
  const points = [{time: bounds.minTime, value: 0}, ...series];
  return points.map(point => `${x(point.time).toFixed(1)},${y(point.value).toFixed(1)}`).join(' ');
}

// El eje de tiempo es el periodo auditado, no la extensión de las operaciones:
// con pocas operaciones las dos curvas se separarían a los extremos de una
// ventana de segundos y la comparación sería ilegible.
function chartBounds(seriesList, window) {
  const all = seriesList.flat();
  const times = [...all.map(point => point.time), ...window];
  const values = [0, ...all.map(point => point.value)];
  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const padding = Math.max(1, (maxValue - minValue) * 0.12);
  return {minTime: Math.min(...times), maxTime: Math.max(...times), minValue: minValue - padding, maxValue: maxValue + padding};
}

function chartGrid(bounds, currency) {
  return [0, 1, 2, 3, 4].map(index => {
    const y = 22 + index * 65;
    const value = bounds.maxValue - index / 4 * (bounds.maxValue - bounds.minValue);
    return `<line class="audit-analysis-grid" x1="58" y1="${y}" x2="878" y2="${y}"/><text class="audit-analysis-axis" x="50" y="${y + 4}" text-anchor="end">${escapeHtml(money(value, currency))}</text>`;
  }).join('');
}

function chartLegend(entries) {
  let x = 72;
  return entries.map(([tone, label]) => {
    const dot = `<circle class="audit-analysis-dot ${tone}" cx="${x}" cy="312" r="5"/>`;
    const text = `<text class="audit-analysis-legend" x="${x + 12}" y="316">${escapeHtml(label)}</text>`;
    x += 28 + label.length * 7.2;
    return dot + text;
  }).join('');
}

// Las operaciones cuya real sigue abierta no se dibujan en ningún sitio: su
// PnL del tester es el corte del rango, no un resultado. El recuento y el
// importe excluido van en el resumen y en la cabecera, no en el gráfico.
function renderChart(targetId, demoTrades, realTrades) {
  const {currency, window} = chartContext;
  const target = document.querySelector(`#${targetId}`);
  const demo = cumulativeSeries(demoTrades);
  const real = cumulativeSeries(realTrades);
  if (!demo.length && !real.length) {
    target.innerHTML = '<p class="audit-analysis-empty">No hay operaciones cerradas para dibujar esta curva.</p>';
    return;
  }
  const bounds = chartBounds([demo, real], window);
  const zeroY = 22 + (bounds.maxValue / (bounds.maxValue - bounds.minValue)) * 260;
  const legend = chartLegend([['demo', 'Demo / Tester'], ['real', 'Real']]);
  target.innerHTML = `<svg viewBox="0 0 930 330" role="img"><title>Comparación de PnL acumulado entre Demo y Real</title>${chartGrid(bounds, currency)}<line class="audit-analysis-zero" x1="58" y1="${zeroY}" x2="878" y2="${zeroY}"/><polyline class="audit-analysis-line demo" points="${curvePoints(demo, bounds)}"/><polyline class="audit-analysis-line real" points="${curvePoints(real, bounds)}"/>${legend}<text class="audit-analysis-axis" x="58" y="300">${escapeHtml(dateLabel(bounds.minTime))}</text><text class="audit-analysis-axis" x="878" y="300" text-anchor="end">${escapeHtml(dateLabel(bounds.maxTime))}</text></svg>`;
}

function auditedPeriod(result) {
  const start = result.period_start_date || dateLabel(result.period_start);
  const end = result.period_end_date || dateLabel(result.period_end);
  return `${start} — ${end}`;
}

function periodWindow(result) {
  return [result.period_start, result.period_end]
    .map(value => new Date(value).getTime()).filter(Number.isFinite);
}

// Mismo criterio que `_drawdown` del motor: equity corrida desde cero y mayor
// caída de pico a valle. Se recalcula sobre la curva dibujada en lugar de leer
// el del veredicto, porque al simular otro lote el del veredicto ya no vale.
function curveDrawdown(series) {
  return worstCurveValley(series)?.depth ?? 0;
}

function worstCurveValley(series) {
  let peak = {time: null, value: 0};
  let worst = null;
  for (const point of series) {
    if (point.value >= peak.value) {
      peak = point;
      continue;
    }
    const depth = peak.value - point.value;
    if (depth > (worst?.depth ?? 0)) worst = {depth, peak, trough: point};
  }
  return worst;
}

// El periodo es el mismo para las dos cuentas y vive en el subtítulo: aquí sólo
// lo que las diferencia, y el recuento que explica de dónde sale cada curva.
function summaryMarkup(trades, currency, pending = []) {
  const gain = trades.reduce((total, trade) => total + Number(trade.profit || 0), 0);
  const drawdown = curveDrawdown(cumulativeSeries(trades));
  const held = pending.reduce((total, trade) => total + Number(trade.profit || 0), 0);
  // El importe excluido se dice, no se esconde: es la diferencia entre esta
  // curva y la que se veía antes, y explica por qué Demo se movió.
  const heldRow = pending.length
    ? `<div><dt>Fuera: sin cerrar en real</dt><dd>${escapeHtml(number(pending.length, 0))} op · ${escapeHtml(money(held, currency))}</dd></div>`
    : '';
  return `<div><dt>PnL cerrado</dt><dd>${escapeHtml(money(gain, currency))}</dd></div>`
    + `<div><dt>Drawdown máximo</dt><dd>${escapeHtml(money(drawdown, currency))}</dd></div>`
    + `<div><dt>Operaciones cerradas</dt><dd>${escapeHtml(number(trades.length, 0))}</dd></div>`
    + heldRow;
}

function groupTotal(group, side) {
  const series = sideSeries(
    side === 'demo' ? group.demo : groupRealTrades(group), group.strategy, side,
  );
  return splitPending(series).settled.reduce((sum, trade) => sum + trade.profit, 0);
}

function simulatedMark(group) {
  if (scaledSide() && scaledLots(group).length) {
    const label = testerMode() ? 'ESCALADA AL LOTE DEL TESTER' : 'ESCALADA AL LOTE REAL';
    return `<small class="lots-changed">${label}</small>`;
  }
  const sides = ['demo', 'real'].filter(side => overrideFor(group.strategy, side) !== null);
  return sides.length ? '<small class="lots-changed">LOTE SIMULADO</small>' : '';
}

// Una real emparejada pero sin cerrar no suma PnL, así que «Real 0,00 €» sin
// más se lee como «no operó». El recuento va al lado del importe.
function openRealMark(group) {
  const open = group.openReal.length;
  if (!open) return '';
  return `<small class="lots-open-real">${open} REAL${open === 1 ? '' : 'ES'} EMPAREJADA${open === 1 ? '' : 'S'} SIN CERRAR</small>`;
}

function strategyButton(group, index) {
  const currency = chartContext.currency;
  const demo = money(groupTotal(group, 'demo'), currency);
  const real = money(groupTotal(group, 'real'), currency);
  return `<button type="button" data-strategy-key="${index}"><strong>${escapeHtml(group.symbol)}</strong><small>${escapeHtml(group.label)}</small><small>Demo ${escapeHtml(demo)} · Real ${escapeHtml(real)}</small>${openRealMark(group)}${simulatedMark(group)}</button>`;
}

// De dónde salió el lote al que se escala. Con la cuenta real al mando son dos
// procedencias observadas: la pareja directa o la real más cercana en el tiempo;
// con el tester al mando sólo hay una —el lote con el que la pareja
// abrió en el backtest—, así que no hay nada que desglosar.
function scaledLotNote(group, side, automatic, executed) {
  const label = side === 'demo' ? 'demo' : 'real';
  if (side === 'real') {
    return `${label} al lote del tester ${lotList(automatic)} sobre ejecutado ${lotList(executed)}`;
  }
  const fromReal = scaledBySource(group, 'real');
  const nearby = scaledBySource(group, 'nearby_real');
  const estimated = scaledBySource(group, 'autolot');
  const declared = scaledBySource(group, 'schedule');
  const origen = [
    fromReal ? `${fromReal} al lote ejecutado en real` : '',
    nearby ? `${nearby} al real más cercano en el tiempo` : '',
    estimated ? `${estimated} por autolote sin referencia real` : '',
    declared ? `${declared} por tramo vigente sin referencia real` : '',
  ].filter(Boolean).join(' · ');
  return `${label} al lote real ${lotList(automatic)} (${origen}) sobre ejecutado ${lotList(executed)}`;
}

function lotNote(group, side) {
  const override = overrideFor(group.strategy, side);
  const executed = side === 'demo' ? group.demoLots : group.realLots;
  const label = side === 'demo' ? 'demo' : 'real';
  const automatic = scaledSide() === side ? scaledLots(group) : [];
  if (automatic.length) return scaledLotNote(group, side, automatic, executed);
  if (override === null) return `${label} ${lotList(executed)}`;
  return `${label} ${number(override, 8)} simulado sobre ${lotList(executed)}`;
}

function selectStrategy(index) {
  const group = strategyRows[index];
  if (!group) return;
  document.querySelectorAll('[data-strategy-key]').forEach(button => button.classList.toggle('active', Number(button.dataset.strategyKey) === index));
  const name = group.label === group.strategy ? group.label : `${group.label} · ${group.strategy}`;
  const lots = `Lote ${lotNote(group, 'demo')} · ${lotNote(group, 'real')}`;
  const open = group.openReal.length;
  const settled = group.demo.filter(trade => !trade.pending_real).length;
  // Sin esta frase la pantalla contradice al veredicto: ahí la pareja existe y
  // encaja al segundo, y aquí parecería que la estrategia no había operado.
  const openNote = open
    ? `<small class="lots-open-real">${open} posición${open === 1 ? '' : 'es'} real${open === 1 ? '' : 'es'} emparejada${open === 1 ? '' : 's'} seguía${open === 1 ? '' : 'n'} abierta${open === 1 ? '' : 's'} al terminar el periodo. Su pareja del tester cerró sólo porque se acabó el rango del backtest, así que ninguna de las dos se dibuja.</small>`
    : '';
  const manual = group.attributed.length ? ` · ${group.attributed.length} ATRIBUIDA${group.attributed.length === 1 ? '' : 'S'}` : '';
  const badge = open
    ? `${settled} DEMO · ${group.real.length} REAL${manual} · ${open} SIN CERRAR, FUERA`
    : `${settled} DEMO · ${group.real.length} REAL EMPAREJADA${group.real.length === 1 ? '' : 'S'}${manual}`;
  document.querySelector('#strategy-heading').innerHTML = `<div><strong>${escapeHtml(group.symbol)}</strong><p>${escapeHtml(name)}</p><small>${escapeHtml(lots)}</small>${openNote}</div><span class="badge idle">${escapeHtml(badge)}</span>`;
  renderChart(
    'strategy-chart',
    splitPending(sideSeries(group.demo, group.strategy, 'demo')).settled,
    sideSeries(groupRealTrades(group), group.strategy, 'real'),
  );
}

function simulatedStrategies() {
  if (scaledSide()) return strategyRows.filter(group => scaledLots(group).length);
  return strategyRows.filter(group => (
    overrideFor(group.strategy, 'demo') !== null || overrideFor(group.strategy, 'real') !== null
  ));
}

// En autolote el detalle por estrategia es la tabla del diálogo: aquí sólo el
// recuento, porque enumerar quince estrategias con su recorrido de lotes deja
// un aviso que nadie lee.
function autolotNotice(changed) {
  const recalculated = changed.reduce((total, group) => total + autolotTrades(group), 0);
  const demoTrades = strategyRows.reduce((total, group) => total + group.demo.length, 0);
  const fromReal = changed.reduce((total, group) => total + scaledBySource(group, 'real'), 0);
  const nearby = changed.reduce((total, group) => total + scaledBySource(group, 'nearby_real'), 0);
  const estimated = changed.reduce((total, group) => total + scaledBySource(group, 'autolot'), 0);
  const declared = changed.reduce((total, group) => total + scaledBySource(group, 'schedule'), 0);
  return {
    heading: 'La curva Demo está escalada al lote de la cuenta real.',
    detail: `${recalculated} de ${demoTrades} operaciones demo escaladas en ${changed.length} estrategia${changed.length === 1 ? '' : 's'}: ${fromReal} al lote de su pareja real${nearby ? `, ${nearby} al lote real observado más próximo de su estrategia` : ''}${estimated ? `, ${estimated} al autolote por no tener referencia real` : ''}${declared ? `, ${declared} al tramo vigente por no tener referencia real` : ''}. El resto conserva su lote de backtest y la curva Real conserva lo ejecutado.`,
  };
}

// El sentido contrario: manda el tester y la que baja es la real. No hay
// procedencias que desglosar —cada cierre copia el lote de su pareja— pero sí
// hay que decir qué se queda fuera: una real sin pareja no tiene lote del que
// copiar y conserva el suyo, así que la curva mezcla dos escalas si las hay.
function testerNotice(changed) {
  const recalculated = changed.reduce((total, group) => total + scaledTrades(group), 0);
  const realTrades = strategyRows.reduce((total, group) => total + groupRealTrades(group).length, 0);
  const extras = unmatchedReals(currentResult).length;
  return {
    heading: 'La curva Real está escalada al lote del tester.',
    detail: `${recalculated} de ${realTrades} operaciones reales escaladas en ${changed.length} estrategia${changed.length === 1 ? '' : 's'}: cada una al lote con el que su pareja del backtest abrió. La curva Demo conserva el lote del tester${extras ? `, y las ${extras} reales sin pareja conservan el que ejecutaron porque no hay pareja de la que copiarlo` : ''}.`,
  };
}

function manualNotice(changed) {
  return {
    heading: 'Estas curvas no son las de la auditoría.',
    detail: changed
      .map(group => `${group.symbol}: ${lotNote(group, 'demo')} · ${lotNote(group, 'real')}`)
      .join(' — '),
  };
}

function renderSimulationNotice() {
  const notice = document.querySelector('#simulation-notice');
  const changed = simulatedStrategies();
  notice.hidden = !changed.length;
  if (notice.hidden) return;
  const {heading, detail} = testerMode() ? testerNotice(changed)
    : autolotMode() ? autolotNotice(changed) : manualNotice(changed);
  notice.innerHTML = `<span class="badge pending">SIMULACIÓN</span><div><strong>${escapeHtml(heading)}</strong><span>${escapeHtml(detail)}</span></div><button type="button" id="simulation-reset" class="secondary">Restablecer</button>`;
}

// El déficit es cuánto se queda el real por debajo del tester, en porcentaje
// del tester. La base se acota a 1 € igual que en el motor: sin eso, una
// estrategia que en demo hizo 0,40 € y en real 0,10 € saldría «-75 %» y se
// colaría por delante de una que perdió cientos.
function reproductionShortfall(group) {
  return LiveAuditReproduction.numbers(group, lotOverrides);
}

// Dirección: igual que el motor para el PnL de cada operación
// (`adverse_shortfall_only`), sólo es defecto que el real **empeore**.
//
// Magnitud: NO la del perfil. `pnl_deviation_warning_pct` mide cuánto puede
// desviarse **un relleno** de su gemelo del tester —calidad de ejecución, un
// 10 %—, y aplicarlo al PnL agregado de una estrategia es otra pregunta.
// Perder algo al pasar de backtest a real no es un defecto: es lo normal, y la
// literatura lo cuantifica. La «regla del 10-20 %» para estrategias bien
// construidas, 15-30 % para un sistema razonablemente modelado, y 20-50 % o
// 30-60 % como deterioro habitual al pasar a capital real. Dentro de esa banda
// no hay nada que denunciar. Avisar al 10 % marcaría como sospechosa a una
// estrategia que se está comportando como se esperaba.
//
// Ninguna fuente fija un umbral canónico: estos son valores por defecto, y
// tocará recalibrarlos contra la población de estrategias de este pipeline.
const REPRODUCTION_EXPECTED_PCT = LiveAuditReproduction.EXPECTED_SHORTFALL_PCT;
const REPRODUCTION_BROKEN_PCT = LiveAuditReproduction.BROKEN_SHORTFALL_PCT;
const REPRODUCTION_MEANINGFUL_AMOUNT = LiveAuditReproduction.MEANINGFUL_AMOUNT;
// La tabla del histórico calla por debajo de ocho operaciones, pero allí se
// contrasta contra una **distribución** y hace falta muestra. Aquí se comparan
// las **mismas** operaciones, emparejadas una a una: con siete parejas se puede
// decir que el real devolvió todo lo que el tester hizo en esas siete, que es
// un hecho sobre esas operaciones y no una inferencia. Probado el mínimo de 8
// sobre la auditoría 148: dejaba sin veredicto a 9 de 15 estrategias.
//
// El corte sale de la propia banda y vive en el módulo, que es quien ordena la
// tabla con él: con `n` operaciones de respaldo, una sola mueve el total `1/n`,
// y por debajo de cinco eso supera el 20 % que se da por normal, o sea que una
// operación suelta puede fabricar el veredicto entero. Ahí el veredicto se
// sigue dando —y sigue siendo rojo si lo es— pero marcado: con dos parejas,
// «no reproduce» es un aviso para mirarlo, no un diagnóstico.
const REPRODUCTION_FEW_PAIRS = LiveAuditReproduction.FEW_PAIRS;

function reproductionVerdict(numbers) {
  return LiveAuditReproduction.verdict(numbers);
}

// El porcentaje sólo se enseña donde significa algo: con las dos partes del
// mismo signo y moviendo importe suficiente. Fuera de ahí era cierto y a la vez
// inservible —un tester de -0,62 € contra un real de 9,19 € daba «-981 %»— y
// además decidía el orden de la tabla, que ahora ordena por gravedad.
function differenceNote(numbers) {
  if (!numbers.pairs) return 'Ninguna operación del tester se ejecutó en la cuenta real.';
  if (Math.max(Math.abs(numbers.demo), Math.abs(numbers.real)) < REPRODUCTION_MEANINGFUL_AMOUNT) {
    return 'Las dos partes apenas mueven dinero aquí: mira el importe, no el porcentaje.';
  }
  if ((numbers.demo >= 0) !== (numbers.real >= 0)) {
    return 'El resultado cambia de signo: el porcentaje no lo mide.';
  }
  return `${numbers.pct > 0 ? '-' : '+'}${number(Math.abs(numbers.pct), 1)} % frente al tester`;
}

function reproductionCounts(group, numbers) {
  const summary = strategySummaries[group.strategy] || {};
  const missing = Number(summary.missing_real || 0);
  const open = group.openReal.length;
  // Lo atribuido a mano respalda el importe real igual que una pareja, así que
  // cuenta para decidir si el veredicto lo decide una sola operación. El
  // criterio es del módulo: es el mismo que ordena la tabla, y antes
  // `Boolean(backing)` lo apagaba justo con cero parejas, donde más falta hace.
  const backing = groupRealTrades(group).length;
  const few = LiveAuditReproduction.fewTrades(numbers);
  const commented = group.attributed.filter(
    trade => trade.attributed_source === 'comment',
  ).length;
  return {
    deviations: Number(summary.with_deviations || 0), missing, open, few,
    pairs: backing, unfilled: backing ? 0 : numbers.testerTrades,
    attributed: group.attributed.length, commented,
    caveats: [
      missing ? `${missing} sin pareja` : '',
      open ? `${open} sin cerrar en real` : '',
    ].filter(Boolean),
  };
}

// La salvedad va pegada al veredicto, no escondida en la columna de al lado:
// quien lee «NO REPRODUCE» en rojo tiene que ver en el mismo sitio que son dos
// operaciones. Es una segunda etiqueta y no un veredicto distinto, porque el
// rojo sigue valiendo: hay que mirarlo, sólo que todavía no es un diagnóstico.
// La calidad tick es del historial de la terminal que ejecutó ese set, no de
// la estrategia. Aquí importa porque decide si el déficit frente al tester se
// puede creer: con el backtest corrido sobre un historial incompleto, retirar
// la estrategia sería castigarla por un problema de datos.
function strategyQuality(result) {
  const quality = new Map();
  (result.comparison_detail?.strategy_summary || []).forEach(row => {
    quality.set(String(row.strategy), {pct: row.history_quality_pct, ok: row.quality_ok});
  });
  (result.strategy_artifacts || []).forEach(row => {
    const key = String(row.strategy);
    if (!quality.has(key)) quality.set(key, {pct: row.history_quality_pct, ok: undefined});
  });
  return quality;
}

function qualityChip(group) {
  const quality = group.quality;
  if (!quality) return '';
  const text = quality.pct == null ? 'SIN CALIDAD TICK' : `CALIDAD TICK ${number(quality.pct)} %`;
  if (quality.ok === false) return `<span class="degradation-status bad">${escapeHtml(text)}</span>`;
  if (quality.pct == null) return `<span class="degradation-status warn">${escapeHtml(text)}</span>`;
  return '';
}

function qualityNote(group) {
  const quality = group.quality;
  if (!quality) return '';
  if (quality.ok === false || quality.pct == null) {
    return `<small class="degradation-off">El backtest de esta estrategia corrió con historial de ticks incompleto${quality.pct == null ? '' : ` (${escapeHtml(number(quality.pct))} %)`}: su déficit frente al tester puede ser del dato, no de la estrategia. Repite la auditoría antes de retirarla.</small>`;
  }
  return `<small>Calidad tick ${escapeHtml(number(quality.pct))} %: el backtest es comparable.</small>`;
}

function fewPairsChip(counts) {
  return counts.few
    ? `<span class="degradation-status info">POCAS OPERACIONES</span>` : '';
}

function fewPairsNote(counts) {
  if (!counts.few) return '';
  if (counts.unfilled) {
    return `<small class="degradation-off">${counts.unfilled === 1 ? 'Es 1 operación' : `Son ${escapeHtml(counts.unfilled)} operaciones`} del tester sin ejecutar: vale para mirarlo, no para concluir sobre la estrategia.</small>`;
  }
  return `<small class="degradation-off">Con ${escapeHtml(counts.pairs)} pareja${counts.pairs === 1 ? '' : 's'}, una sola operación mueve el total más que el ${escapeHtml(number(REPRODUCTION_EXPECTED_PCT, 0))} % que se da por normal: vale para mirarlo, no para concluir sobre la estrategia.</small>`;
}

// Sólo lleva casilla lo que tiene un problema: validar es decir «ya la he
// mirado», y de lo que ya reproduce no hay nada que mirar. Son los mismos dos
// veredictos que la portada enseña, porque la casilla existe para sacarlos de
// ahí. Una fila que conserva su marca la sigue llevando aunque haya mejorado,
// o no habría forma de retirarla.
const REVIEWABLE_VERDICTS = ['AVISO', 'NO REPRODUCE'];

function reviewDate(value) {
  const parsed = new Date(value || '');
  return Number.isNaN(parsed.getTime()) ? '' : parsed.toLocaleDateString('es-ES');
}

function reviewNote(mark, done, pct) {
  if (done) {
    const since = reviewDate(mark.at);
    return `<small>Fuera de Portafolios activos${since ? ` desde el ${escapeHtml(since)}` : ''}.</small>`;
  }
  if (mark) {
    return `<small class="degradation-off">La validaste con ${escapeHtml(mark.verdict)} y ha empeorado${escapeHtml(LiveAuditReproduction.reviewDegradation(mark, pct))}: vuelve a avisar hasta que la mires otra vez.</small>`;
  }
  return '<small>Márcala cuando la hayas revisado: deja de contar en Portafolios activos.</small>';
}

function reviewCell(group, label, pct) {
  const mark = reviews[group.strategy];
  if (!REVIEWABLE_VERDICTS.includes(label) && !mark) {
    return '<td class="audit-analysis-review"><small>—</small></td>';
  }
  const done = LiveAuditReproduction.reviewed(reviews, group.strategy, label, pct);
  return `<td class="audit-analysis-review"><label><input type="checkbox"
    data-review="${escapeHtml(group.strategy)}"${done ? ' checked' : ''}><span>Validada</span></label>${reviewNote(mark, done, pct)}</td>`;
}

// Las reales atribuidas suman en el importe Real y **no** tienen fila en el
// detalle de operaciones, porque ninguna operación del tester las reclamó: de
// ahí que sumar el detalle no dé este número. La nota lo dice y dice de dónde
// salió cada atribución, que es lo único que el usuario puede corregir.
function attributedNote(counts) {
  if (!counts.attributed) return '';
  const manual = counts.attributed - counts.commented;
  const parts = [
    counts.commented ? `${counts.commented} por el comentario del EA` : '',
    manual ? `${manual} por el Excel de atribución` : '',
  ].filter(Boolean).join(' y ');
  return `<small class="lots-autolot-note">+ ${escapeHtml(parts)}: suman en Real sin `
    + 'fila propia en el detalle de operaciones</small>';
}

function valleyTone(loss, depths) {
  if (!depths?.length) return '';
  if (loss > depths[0]) return 'bad';
  if (depths.slice(1).some(depth => loss > depth)) return 'warn';
  if (depths.length === 3 && loss < depths[2]) return 'good';
  return '';
}

function valleyEndpoints(worst, currency, periodStart) {
  if (!worst) return '';
  const {peak, trough} = worst;
  const peakDate = peak.time ?? periodStart;
  const peakLabel = peakDate ? dateLabel(peakDate) : 'inicio del periodo';
  const maximum = `${peak.value > 0 ? '+' : ''}${money(peak.value, currency)}`;
  return `<small>Máximo ${escapeHtml(maximum)} · ${escapeHtml(peakLabel)}</small>`
    + `<small>Fondo ${escapeHtml(money(trough.value, currency))} · ${escapeHtml(dateLabel(trough.time))}</small>`;
}

function portfolioValleyCell(group, currency, periodStart) {
  const valley = portfolioValleys?.[`${group.strategy}|${group.label}`];
  const real = [...group.real, ...(group.attributed || [])];
  const missingVolume = real.some(trade => {
    const volume = Number(trade.volume);
    return !Number.isFinite(volume) || volume <= 0;
  });
  const missingClose = real.some(trade => !Number.isFinite(Date.parse(trade.close_time)));
  const curve = valley?.lot > 0 && !missingVolume && !missingClose
    ? cumulativeSeries(real.map(trade => ({
      close_time: trade.close_time, profit: scaledProfit(trade, valley.lot),
    })))
    : [];
  const worst = worstCurveValley(curve);
  const depth = Math.round((worst?.depth ?? 0) * 100) / 100;
  const tone = curve.length ? valleyTone(depth, valley?.depths) : '';
  const labels = {bad: 'Supera el peor valle histórico', warn: 'Supera un valle histórico menor', good: 'Caída inferior a los tres valles históricos'};
  const amount = curve.length ? escapeHtml(money(depth ? -depth : 0, currency)) : '—';
  const valleyMarkup = tone
    ? `<span class="degradation-status ${tone}" title="${labels[tone]}">${amount}</span>`
    : `<strong>${amount}</strong>`;
  const missing = missingVolume ? 'Falta el lote ejecutado de algún cierre'
    : missingClose ? 'Falta la fecha de algún cierre' : '';
  const lot = valley?.lot ? `Lote inicial ${number(valley.lot, 8)}` : 'Lote inicial no disponible';
  const net = curve.length ? ` · Net Total ${money(curve.at(-1).value, currency)}` : '';
  const depths = valley?.depths?.map(depth => money(-depth, currency)).join(' · ');
  const note = depths ? `Backtest ${depths}` : (portfolioValleys === null ? 'Cargando valles…'
    : valley?.missing_rate ? `Sin cambio de ${valley.missing_rate} a ${currency}`
      : valley?.depths ? 'Sin valles en el backtest' : 'Histórico no disponible');
  const endpoints = valleyEndpoints(worst, currency, periodStart);
  return `<td class="audit-analysis-valleys">${valleyMarkup}${endpoints}`
    + (missing ? `<small>${escapeHtml(missing)}</small>` : '')
    + `<small>${escapeHtml(lot + net)}</small><small>${escapeHtml(note)}</small></td>`;
}

function reproductionRealCell(group, real, currency) {
  const lot = LiveAuditReproduction.latestRealLot(group);
  const note = lot === null ? 'Último lote —' : `Último lote ${number(lot, 8)}`;
  return `<td><strong>${escapeHtml(money(real, currency))}</strong><small>${escapeHtml(note)}</small></td>`;
}

function strategyRowClass(strategy) {
  return excludedStrategies.has(String(strategy)) ? ' class="member-excluded"' : '';
}

function strategyHeading(strategy, symbol, name) {
  const exclusion = excludedStrategies.get(String(strategy));
  const note = exclusion
    ? `<small class="audit-exclusion-date">${escapeHtml(LiveAuditReproduction.exclusionLabel(exclusion))}</small>` : '';
  return `<th scope="row"><strong>${escapeHtml(symbol || '—')}</strong><small>${escapeHtml(name)}</small>${note}</th>`;
}

function unmeasuredExclusionRows(rows, columns) {
  const measured = new Set(rows.map(row => String(row.strategy)));
  return [...excludedStrategies.values()].filter(row => !measured.has(String(row.strategy))).map(row => `<tr class="member-excluded">
    ${strategyHeading(row.strategy, row.symbol, row.set_name || row.strategy)}
    <td class="audit-exclusion-empty" colspan="${columns - 1}">—</td>
  </tr>`).join('');
}

function reproductionRow(group, currency) {
  const numbers = reproductionShortfall(group);
  const [label, tone, help] = reproductionVerdict(numbers);
  const counts = reproductionCounts(group, numbers);
  const sign = numbers.real - numbers.demo >= 0 ? '+' : '';
  const name = group.label === group.strategy ? group.label : `${group.label} · ${group.strategy}`;
  const partial = counts.caveats.length
    ? `<small class="degradation-off">Comparación parcial: ${counts.caveats.join(' · ')}</small>`
    : '';
  return `<tr${strategyRowClass(group.strategy)}>
    ${strategyHeading(group.strategy, group.symbol, name)}
    <td><strong>${escapeHtml(money(numbers.demo, currency))}</strong></td>
    ${reproductionRealCell(group, numbers.real, currency)}
    ${portfolioValleyCell(group, currency, currentResult?.period_start)}
    <td><strong>${escapeHtml(`${sign}${money(numbers.real - numbers.demo, currency)}`)}</strong><small>${escapeHtml(differenceNote(numbers))}</small></td>
    <td><strong>${escapeHtml(group.real.length)} emparejadas</strong>${attributedNote(counts)}${counts.deviations ? `<small class="degradation-off">${escapeHtml(counts.deviations)} con desviación</small>` : ''}${partial}</td>
    <td><span class="degradation-status ${tone}">${escapeHtml(label)}</span>${fewPairsChip(counts)}${qualityChip(group)}<small>${escapeHtml(help)}</small>${fewPairsNote(counts)}${qualityNote(group)}</td>
    ${reviewCell(group, label, numbers.pct)}
  </tr>`;
}

// La tabla de abajo habla de un periodo concreto; sin decir cuál, una
// captura suya no se puede volver a situar.
function renderPeriodNote() {
  const note = document.querySelector('#reproduction-period');
  if (!note || !currentResult) return;
  const span = spanLabel(currentResult.period_start, currentResult.period_end);
  const days = Math.round(
    (new Date(currentResult.period_end) - new Date(currentResult.period_start)) / 86400000,
  );
  const length = Number.isFinite(days) && days > 0
    ? ` · ${days} día${days === 1 ? '' : 's'}` : '';
  note.textContent = span ? `Periodo auditado: ${span}${length}.` : '';
}

// A qué escala están los importes que la tabla compara. Sin ninguna columna al
// mando las dos partes corren a lo que ejecutaron, y entonces buena parte de la
// diferencia es tamaño de posición y no comportamiento: hay que decirlo, o el
// veredicto se lee como si midiera otra cosa.
function scalingNote() {
  if (testerMode()) {
    return 'Los importes de la cuenta real están escalados al lote del tester, así que la diferencia ya no mide el tamaño de la posición.';
  }
  if (autolotMode()) {
    return 'Los importes de la demo están escalados al lote de la cuenta real, así que la diferencia ya no mide el tamaño de la posición.';
  }
  return 'La demo corre al lote del backtest y la real al suyo, así que buena parte de la diferencia es tamaño: marca una de las dos columnas en la simulación de lotes para comparar comportamiento.';
}

function renderReproduction() {
  const currency = chartContext.currency;
  renderPeriodNote();
  const ranked = [...reproductionRows].sort((a, b) => (
    LiveAuditReproduction.compare(reproductionShortfall(a), reproductionShortfall(b))
  ));
  const pending = ranked.filter(group => {
    const numbers = reproductionShortfall(group);
    const [label] = reproductionVerdict(numbers);
    return !LiveAuditReproduction.reviewed(reviews, group.strategy, label, numbers.pct);
  });
  const reviewed = ranked.length - pending.length;
  const rows = ranked.map(group => reproductionRow(group, currency)).join('') + unmeasuredExclusionRows(ranked, 8);
  document.querySelector('#reproduction-body').innerHTML = rows
    || '<tr><td colspan="8" class="audit-analysis-empty">No hay estrategias en este resultado.</td></tr>';
  // Grave y aviso no se suman en un único «a revisar»: si lo hicieran, dos
  // estrategias que no reproducen quedarían escondidas entre seis que sólo
  // rinden menos, y el badge dejaría de decir con qué urgencia mirarlo.
  const verdicts = pending.map(group => reproductionVerdict(reproductionShortfall(group))[0]);
  const broken = verdicts.filter(label => label === 'NO REPRODUCE').length;
  const warnings = verdicts.filter(label => label === 'AVISO').length;
  const badge = document.querySelector('#reproduction-count');
  badge.textContent = [
    broken ? `${broken} NO REPRODUCE${broken === 1 ? '' : 'N'}` : '',
    warnings ? `${warnings} AVISO${warnings === 1 ? '' : 'S'}` : '',
    reviewed ? `${reviewed} ${reviewed === 1 ? 'VALIDADA' : 'VALIDADAS'}` : '',
  ].filter(Boolean).join(' · ') || `${pending.length} SIN AVISOS`;
  badge.className = `badge ${broken ? 'failed' : warnings ? 'pending' : 'idle'}`;
  const criterion = `Perder algo al pasar de backtest a real es lo normal, así que hasta el ${number(REPRODUCTION_EXPECTED_PCT, 0)} % de déficit se da por bueno; entre ahí y el ${number(REPRODUCTION_BROKEN_PCT, 0)} % avisa, y por encima —o si la cuenta pierde donde el tester ganaba— se marca NO REPRODUCE. Son valores por defecto tomados de las bandas de deterioro publicadas (10-20 % para una estrategia bien construida, 20-60 % habitual), no un umbral canónico: conviene recalibrarlos contra tus propias estrategias. Antes de graduar nada se miran dos cosas: si la cuenta no ejecutó ninguna operación del tester es NO REPRODUCE aunque el tester perdiera dinero —no hay deterioro que medir, no hay nada ejecutado—, y si las dos partes mueven menos de ${number(REPRODUCTION_MEANINGFUL_AMOUNT, 0)} US$ se marca POCO IMPORTE y no se gradúa, porque ahí un céntimo mueve el porcentaje decenas de puntos. El porcentaje sólo se enseña con las dos partes del mismo signo; cruzadas, lo dice el veredicto con palabras. Con menos de ${number(REPRODUCTION_FEW_PAIRS, 0)} operaciones de respaldo —parejas, o las del tester sin ejecutar— una sola mueve el total más que esa banda, así que el veredicto se da igual pero marcado POCAS OPERACIONES: sirve para mirarlo, no para concluir.`;
  // Una estrategia cuyo backtest corrió sobre un historial incompleto no se
  // puede retirar por su déficit: el déficit puede ser del dato.
  const doubtful = ranked.filter(group => group.quality
    && (group.quality.ok === false || group.quality.pct == null));
  const qualityWarning = doubtful.length
    ? ` ${doubtful.length} estrategia(s) corrieron el tester sin la calidad tick exigida (${doubtful.map(group => `${group.symbol} ${group.quality.pct == null ? 'sin informar' : `${number(group.quality.pct)} %`}`).join(', ')}): su veredicto no sirve para decidir si se retiran.`
    : '';
  document.querySelector('#reproduction-note').textContent = `${criterion} ${scalingNote()}${qualityWarning}`;
}

function storedAttribution() {
  return currentResult.analysis?.tolerances?.real_attribution || {};
}

// Los lotes que el usuario declaró vigentes desde una fecha. No son el lote de
// la cuenta real que se teclea al configurar el uso —ése sigue siendo cosa de
// la pantalla de configuración, y esta pantalla no lo toca—: éstos lo continúan
// desde el día en que lo cambió a mano, de modo que lo ejecutado antes del
// cambio se sigue midiendo con el lote de entonces.
function storedLotSchedule() {
  return currentResult.analysis?.tolerances?.real_lot_schedule || {};
}

function strategyLabel(strategy) {
  const group = strategyRows.find(row => row.strategy === strategy);
  return group ? group.label : strategy;
}

// A quién pertenece el lote nuevo. El Excel manda si ya se pronunció; si no,
// se ofrecen las estrategias que operan ese símbolo. Cuando son varias no se
// adivina: la banda de pertenencia va por símbolo justamente porque el magic
// del terminal real no identifica al miembro.
function scheduleCandidates(row) {
  const named = attributionOf(row).strategy;
  const byName = strategyRows.filter(group => group.strategy === named);
  if (byName.length) return byName;
  const symbol = String(row.real.symbol || '').toLowerCase();
  return strategyRows.filter(group => String(group.symbol || '').toLowerCase() === symbol);
}

// Cada regla recuerda de qué fichero salió, así que se puede retirar un Excel
// equivocado sin perder los demás. Lo guardado antes de que existiera ese campo
// no tiene fichero y se agrupa aparte, para que tampoco quede atrapado.
function attributionSources() {
  const stored = storedAttribution();
  const counts = new Map();
  Object.values(stored.rules || {}).forEach(rule => {
    const key = String(rule.source || '');
    counts.set(key, (counts.get(key) || 0) + 1);
  });
  const named = Object.entries(stored.sources || {}).map(([sha256, source]) => ({
    sha256, name: source?.name || 'Excel sin nombre', operations: counts.get(sha256) || 0,
    uploadedAt: reconciliationUploads.attribution?.[sha256] || '',
  }));
  if (counts.get('')) {
    named.push({sha256: '', name: 'Subidas anteriores', operations: counts.get('')});
  }
  return named.sort((a, b) => (b.uploadedAt || '').localeCompare(a.uploadedAt || '')
    || a.name.localeCompare(b.name, 'es'));
}

function reconciliationDownload(kind, digest, name) {
  const url = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/reconciliation-files/${kind}/${encodeURIComponent(digest)}`;
  return `<a class="reconciliation-download" href="${escapeHtml(url)}" download
    aria-label="Descargar ${escapeHtml(name)}">Descargar</a>`;
}

function reconciliationFileRow(kind, source, details, removeAttribute) {
  const name = escapeHtml(source.name);
  const date = source.uploadedAt
    ? `Subido el <time datetime="${escapeHtml(source.uploadedAt)}">${escapeHtml(dateTime(source.uploadedAt))}</time>`
    : 'Sin fecha registrada';
  return `<li class="reconciliation-row">
    <strong>${name}</strong>
    <span class="reconciliation-detail">${escapeHtml(details)}</span>
    <span class="reconciliation-date">${date}</span>
    <div class="reconciliation-row-actions">
      ${source.uploadedAt ? reconciliationDownload(kind, source.sha256, source.name)
        : '<span title="Se subió antes de guardar los originales. Vuelve a subir el mismo archivo para poder descargarlo: lo ya atribuido no cambia.">Original no disponible</span>'}
      <button type="button" class="reconciliation-remove" ${removeAttribute}
        aria-label="Quitar ${name}">Quitar</button>
    </div>
  </li>`;
}

function reconciliationList(title, rows) {
  return `<h3>${title}</h3><ul aria-label="${title}">${rows.join('')}</ul>`;
}

function renderAttributionSources() {
  const target = document.querySelector('#attribution-sources');
  const sources = attributionSources();
  target.hidden = !sources.length;
  document.querySelector('[data-clear-attribution]').hidden = target.hidden;
  if (target.hidden) return;
  target.innerHTML = reconciliationList('Excel subidos', sources.map(source => reconciliationFileRow(
    'attribution', source, `${number(source.operations, 0)} ${source.operations === 1 ? 'operación' : 'operaciones'}`,
    `data-remove-source="${escapeHtml(source.sha256)}"`,
  )));
}

// Las parejas elegidas en la pantalla no salen de ningún fichero y no se listan
// aquí: se deshacen en su propia fila, en «Ver resultado».
function renderPairSources() {
  const target = document.querySelector('#pair-sources');
  const pairs = Object.values(currentResult.analysis?.tolerances?.manual_pairs || {});
  const sources = Object.entries(pairSources).map(([sha256, name]) => ({
    sha256, name: name || 'Excel sin nombre',
    links: pairs.filter(pair => pair.source === sha256).length,
    uploadedAt: reconciliationUploads['manual-pairs']?.[sha256] || '',
  })).sort((a, b) => b.uploadedAt.localeCompare(a.uploadedAt) || a.name.localeCompare(b.name, 'es'));
  target.hidden = !sources.length;
  if (target.hidden) return;
  target.innerHTML = reconciliationList('Correcciones de enlaces', sources.map(source => reconciliationFileRow(
    'manual-pairs', source, `${number(source.links, 0)} ${source.links === 1 ? 'enlace' : 'enlaces'}`,
    `data-remove-pair-source="${escapeHtml(source.sha256)}"`,
  )));
}

// Declarar un lote con la fecha equivocada es el error fácil de este botón,
// así que cada tramo se enseña con su ✕. Sin esta lista sería una calle de un
// solo sentido, igual que lo era la atribución antes de recordar su fichero.
function storedCommentLinks() {
  return currentResult.analysis?.tolerances?.comment_links || {};
}

// La tabla la aporta el usuario; su disponibilidad no depende del broker.
function renderCommentLinks() {
  document.querySelector('#comment-links-upload').hidden = false;
  const target = document.querySelector('#comment-links-source');
  const links = storedCommentLinks();
  const rules = Object.keys(links.rules || {}).length;
  target.hidden = !rules;
  if (target.hidden) return;
  const source = {
    name: links.source_name || 'Documento sin nombre',
    sha256: links.source_sha256,
    uploadedAt: reconciliationUploads['comment-links']?.[links.source_sha256],
  };
  target.innerHTML = reconciliationList('Comentarios del EA', [reconciliationFileRow(
    'comment-links', source, `${number(rules, 0)} ${rules === 1 ? 'enlace' : 'enlaces'}`,
    'data-clear-comment-links',
  )]);
}

function renderLotSchedule() {
  const target = document.querySelector('#lot-schedule-sources');
  const schedule = storedLotSchedule();
  const rows = Object.entries(schedule).flatMap(([strategy, steps]) => (steps || []).map(
    (step, index) => `<li class="reconciliation-row">
      <strong>${escapeHtml(strategyLabel(strategy))}</strong>
      <span class="reconciliation-detail">${escapeHtml(number(step.lot, 4))} lotes</span>
      <span class="reconciliation-date">Desde ${escapeHtml(dateTime(step.from))}</span>
      <div class="reconciliation-row-actions"><button type="button" class="reconciliation-remove"
        data-remove-step="${escapeHtml(strategy)}" data-remove-index="${index}"
        aria-label="Quitar tramo de ${escapeHtml(strategyLabel(strategy))} desde ${escapeHtml(dateTime(step.from))}">Quitar</button></div>
    </li>`,
  ));
  target.hidden = !rows.length;
  if (target.hidden) return;
  target.innerHTML = reconciliationList('Lotes declarados', rows);
}

function discardedHelp(row) {
  const band = row.portfolio_lot_band;
  const lote = `${number(row.real.volume, 4)} lotes`;
  return band
    ? `El auditor la descartó antes de comparar: ${lote} queda fuera de lo que el portafolio opera en ${row.real.symbol} (${number(band[0], 4)} a ${number(band[1], 4)}). No está en la curva Real. Si subiste el lote a mano, decláralo aquí; si es de otra estrategia, atribúyela en el Excel.`
    : `El auditor la descartó antes de comparar porque su lote no es de los que opera el portafolio. No está en la curva Real. Si subiste el lote a mano, decláralo aquí; si es de otra estrategia, atribúyela en el Excel.`;
}

// El botón que convierte «la descartó el filtro» en «desde aquí opero esto».
// La fecha no se teclea: es la apertura de esta misma operación, que es la
// primera que llevó el lote nuevo. Teclearla a mano invita a equivocarse por
// un día y a dejar fuera justo la operación que se quería recuperar.
function scheduleControl(row) {
  const lot = Number(row.real.volume);
  const candidates = scheduleCandidates(row);
  if (!(lot > 0) || !candidates.length) return '';
  const picker = candidates.length > 1
    ? `<select data-schedule-pick aria-label="Estrategia que pasa a operar ese lote">${candidates
        .map(group => `<option value="${escapeHtml(group.strategy)}">${escapeHtml(group.label)}</option>`)
        .join('')}</select>`
    : `<input type="hidden" data-schedule-pick value="${escapeHtml(candidates[0].strategy)}">`;
  const named = candidates.length === 1 ? ` en ${escapeHtml(candidates[0].label)}` : '';
  // El atributo lleva el lote **en crudo**, no `number(lot)`: ése lo formatea
  // en es-ES y «0,04» con coma vuelve `NaN` al releerlo, así que el botón se
  // pintaba y al pulsarlo no hacía nada. Formatear es cosa del texto.
  return `<div class="lot-schedule-offer">${picker}<button type="button" class="lot-schedule-apply"
    data-schedule-lot="${escapeHtml(lot)}"
    data-schedule-from="${escapeHtml(row.real.open_time)}"
    >Desde aquí opero ${escapeHtml(number(lot, 4))}${named}</button></div>`;
}

function unaccountedRow(row, currency) {
  const discarded = row.status === 'discarded';
  const label = discarded ? 'DESCARTADA POR LOTE' : 'PENDIENTE DE INVESTIGACIÓN';
  const trade = row.real;
  const help = discarded ? discardedHelp(row)
    : 'El Excel no dice nada de esta operación: no suma en ninguna estrategia y sigue en la curva Real.';
  return `<tr>
    <th><strong>${escapeHtml(trade.symbol)} · ${escapeHtml(number(trade.volume, 4))} lotes</strong><small>${escapeHtml(trade.side)}</small>${trade.position_id ? `<small>ticket ${escapeHtml(trade.position_id)}</small>` : ''}</th>
    <td>${escapeHtml(dateTime(trade.open_time))}</td>
    <td>${escapeHtml(dateTime(trade.close_time))}</td>
    <td><strong>${escapeHtml(money(trade.profit, currency))}</strong></td>
    <td><span class="degradation-status warn">${escapeHtml(label)}</span><small>${escapeHtml(help)}</small>${discarded ? scheduleControl(row) : ''}</td>
  </tr>`;
}

function renderUncomparedUnaccounted() {
  setValidatedRows('real', []);
  document.querySelector('#unaccounted-body').innerHTML =
    '<tr><td colspan="5" class="audit-analysis-empty">Esta ejecución no llegó a comparar, '
    + 'así que no hay reales emparejadas ni sin pareja que cuadrar.</td></tr>';
  const badge = document.querySelector('#unaccounted-count');
  badge.textContent = 'SIN COMPARACIÓN';
  badge.className = 'badge pending';
  renderAttributionSources();
  renderPairSources();
  renderLotSchedule();
  renderCommentLinks();
  document.querySelector('#unaccounted-note').textContent =
    'El cuadre necesita la comparación del manager. Mientras no exista, que esta '
    + 'lista esté vacía no significa que todas las reales estén explicadas.';
}

// El objetivo es que todo cuadre: cada real cerrada acaba emparejada, atribuida
// a una estrategia, o aquí, dicha con su motivo. Nada se pierde en silencio.
function renderUnaccounted() {
  const currency = chartContext.currency;
  // Sin comparación no hay nada que cuadrar, y decir «todo cuadrado» por una
  // lista vacía es la misma mentira que pintar de verde un uso sin medir.
  if (!currentResult?.comparison_detail) return renderUncomparedUnaccounted();
  const rows = unaccountedRows(currentResult).sort(
    (a, b) => new Date(a.real.open_time) - new Date(b.real.open_time),
  );
  const pending = rows.filter(row => attributionOf(row).state === 'pending');
  const excluded = rows.filter(row => attributionOf(row).state === 'excluded');
  const attributed = rows.filter(row => attributionOf(row).state === 'attributed');
  setValidatedRows('real', rows.filter(row => attributionOf(row).state !== 'pending').map(
    row => resolvedRealRow(row, currency),
  ));
  document.querySelector('#unaccounted-body').innerHTML = pending.length
    ? pending.map(row => unaccountedRow(row, currency)).join('')
    : '<tr><td colspan="5" class="audit-analysis-empty">No quedan operaciones reales pendientes de cuadre.</td></tr>';
  const sum = list => list.reduce((total, row) => total + Number(row.real.profit || 0), 0);
  const badge = document.querySelector('#unaccounted-count');
  const resolved = excluded.length + attributed.length;
  badge.textContent = [
    pending.length ? `${pending.length} POR INVESTIGAR` : '',
    resolved ? `${resolved} EN LA TABLA FINAL` : '',
  ].filter(Boolean).join(' · ') || 'TODO CUADRADO';
  badge.className = `badge ${pending.length ? 'pending' : 'idle'}`;
  const discarded = pending.filter(row => row.status === 'discarded');
  // El recuento guardado puede ser mayor que el de esta auditoría: la
  // atribución se acumula y conserva lo dicho de ejecuciones anteriores.
  const stored = Object.keys(storedAttribution().rules || {}).length;
  renderAttributionSources();
  renderPairSources();
  renderLotSchedule();
  renderCommentLinks();
  document.querySelector('#unaccounted-note').textContent = [
    stored
      ? `Hay ${stored} operacion${stored === 1 ? '' : 'es'} guardada${stored === 1 ? '' : 's'} en la atribución de este uso; cada Excel que subas se suma a lo anterior, no lo reemplaza.` : '',
    attributed.length
      ? `${attributed.length} reales sin pareja (${money(sum(attributed), currency)}) ya están atribuidas y suman en el real de su estrategia.` : '',
    excluded.length
      ? `${excluded.length} (${money(sum(excluded), currency)}) quedan fuera por indicación tuya: no están en la curva Real ni en ninguna estrategia.` : '',
    pending.length
      ? `${pending.length} (${money(sum(pending), currency)}) siguen sin explicar: cuentan en la curva Real porque la cuenta movió ese dinero, pero no en ninguna estrategia.`
      : 'No queda ninguna real sin explicar.',
    discarded.length
      ? `De ellas, ${discarded.length} (${money(sum(discarded), currency)}) las descartó el filtro de lote antes de comparar: ésas no están en la curva Real hasta que el Excel diga que son del portafolio.` : '',
  ].filter(Boolean).join(' ');
}

function resolvedRealRow(row, currency) {
  const trade = row.real;
  const resolution = {
    comment: 'Comentario del EA',
    non_counting_comment: 'No contabilizan',
  }[row.attribution.source] || 'Excel de atribución';
  const {state, strategy, reason} = attributionOf(row);
  const detail = [
    trade.position_id ? `Ticket ${trade.position_id}` : '',
    dateTime(trade.close_time), money(trade.profit, currency),
    state === 'attributed' ? row.attribution.strategy_set || strategy : reason,
  ].filter(Boolean).join(' · ');
  return {
    title: `${trade.symbol} · ${number(trade.volume, 4)} lotes`, detail, resolution,
    verdict: state === 'attributed' ? 'ATRIBUIDA' : 'FUERA DEL PORTAFOLIO',
  };
}

// Por qué esta fila no tiene real. El auditor deja escrito si había una
// candidata más cercana que no consumió: cuando la hay, el problema es el
// emparejamiento y no la cuenta, y lo que toca es emparejarla a mano desde Ver
// resultado. El lote esperado se escribe aunque no exista la real, porque es
// lo que habría llevado.
function unpairedTesterHelp(row) {
  const esperado = Number(row.limits?.volume_expected_real);
  const lote = Number.isFinite(esperado) && esperado > 0
    ? ` La real habría llevado ${number(esperado, 4)} lotes.` : '';
  // Antes esta fila acusaba a la tolerancia de apertura con un candidato a 0 s
  // delante: quien la leía buscaba el fallo en el emparejamiento y la causa
  // estaba en el documento de comentarios, que da esa real a otra estrategia.
  const owner = row.nearest_unused_real_owner;
  if (owner?.strategy) {
    return `La real libre más cercana la reclama ${owner.strategy_set || owner.strategy} `
      + `en tu documento de comentarios del EA, así que no puede emparejarse aquí. `
      + `Si el comentario de esa operación es de esta estrategia, corrige el documento `
      + `y vuelve a subirlo.${lote}`;
  }
  if (row.nearest_unused_real?.open_time) {
    const delta = Number(row.measurements?.nearest_open_time_delta_seconds);
    const fuera = Number.isFinite(delta) ? ` por ${number(delta, 0)} s` : '';
    return `Había una real libre más cercana que no se consumió${fuera}: el fallo puede ser `
      + `del emparejamiento y no de la cuenta.${lote}`;
  }
  return `Ninguna real libre con el mismo símbolo y lado la reclamó dentro de la `
    + `tolerancia de tiempo.${lote}`;
}

function unpairedReviewCell(row) {
  const key = testerPairKey(row.tester || {});
  return `<td class="audit-analysis-review"><label><input type="checkbox"
    data-unpaired-review="${escapeHtml(key)}"><span>Validada</span></label>
    <small>Márcala cuando la hayas mirado: deja de contar en Portafolios activos.</small></td>`;
}

function unpairedTesterRow(row, currency) {
  const tester = row.tester || {};
  return `<tr>
    <th><strong>${escapeHtml(tester.symbol)} · ${escapeHtml(number(tester.volume, 4))} lotes</strong><small>${escapeHtml(tester.side)}</small><small>${escapeHtml(row.strategy_set || row.strategy)}</small>${row.strategy_set ? `<small>${escapeHtml(row.strategy)}</small>` : ''}</th>
    <td>${escapeHtml(dateTime(tester.open_time))}</td>
    <td>${escapeHtml(dateTime(tester.close_time))}</td>
    <td>${escapeHtml(money(tester.profit, currency))}</td>
    <td><span class="degradation-status warn">SIN REAL</span><small>${escapeHtml(unpairedTesterHelp(row))}</small></td>
    ${unpairedReviewCell(row)}
  </tr>`;
}

function reviewedUnpairedRows(unpaired) {
  const operations = LiveAuditReproduction.comparisonRows(currentResult.comparison_detail);
  const byKey = new Map(operations.map(row => [testerPairKey(row.tester || {}), row]));
  const counts = new Map();
  const resolvedByExcel = new Set();
  unpaired.forEach(row => {
    const key = testerPairKey(row.tester || {});
    byKey.set(key, row);
    counts.set(key, (counts.get(key) || 0) + 1);
    if (row.manual_unpaired) resolvedByExcel.add(key);
  });
  const reviewedKeys = new Set([...Object.keys(unpairedReviews), ...resolvedByExcel]);
  return [...reviewedKeys].map(key => {
    const mark = unpairedReviews[key];
    const row = byKey.get(key);
    const parts = key.split('|');
    const symbol = row?.tester?.symbol || parts.at(-4) || 'Operación del tester';
    const opened = row?.tester?.open_time || parts.at(-2);
    const strategy = row?.strategy || parts.slice(0, -4).join('|');
    const count = counts.get(key) || 0;
    const detail = [row?.strategy_set, strategy, count > 1 ? `${count} cierres con esta resolución` : ''];
    const verdict = !row ? 'FUERA DEL RESULTADO ACTUAL'
      : row.status !== 'missing' ? 'FUERA DEL CUADRE ACTUAL'
      : resolvedByExcel.has(key) ? 'RESUELTA EN EL EXCEL' : 'SIN REAL';
    return {key, title: [symbol, opened ? dateTime(opened) : ''].filter(Boolean).join(' · '),
      detail: detail.filter(Boolean).join(' · '), verdict, mark};
  });
}

// El PnL de estas filas es el del tester y nada más: la cuenta no abrió la
// operación, así que no hay real que sumar ni restar. Por eso la tabla dice
// cuánto dejó de mover la cuenta, no cuánto se desvió.
function renderUnlinkedTester() {
  const currency = chartContext.currency;
  const rows = LiveAuditReproduction.unpairedTester(currentResult).slice().sort(
    (left, right) => new Date(left.tester?.open_time) - new Date(right.tester?.open_time),
  );
  const pending = rows.filter(row => !LiveAuditReproduction.unpairedAnswered(unpairedReviews, row));
  const done = rows.length - pending.length;
  setValidatedRows('unpaired-review', reviewedUnpairedRows(rows));
  document.querySelector('#unlinked-tester-body').innerHTML = pending.length
    ? pending.map(row => unpairedTesterRow(row, currency)).join('')
    : '<tr><td colspan="6" class="audit-analysis-empty">No quedan operaciones sin revisar en esta tabla.</td></tr>';
  const badge = document.querySelector('#unlinked-tester-count');
  badge.textContent = [
    pending.length ? `${pending.length} POR MIRAR` : '',
    done ? `${done} EN LA TABLA FINAL` : '',
  ].filter(Boolean).join(' · ') || 'TODO ENLAZADO';
  badge.className = `badge ${pending.length ? 'pending' : 'idle'}`;
  const suma = rows.reduce((total, row) => total + Number(row.tester?.profit || 0), 0);
  document.querySelector('#unlinked-tester-note').textContent = rows.length
    ? `${rows.length} operaci${rows.length === 1 ? 'ón' : 'ones'} sin real, `
      + `${rows.length - pending.length} resuelta${rows.length - pending.length === 1 ? '' : 's'} o validada${rows.length - pending.length === 1 ? '' : 's'}. `
      + `En el tester sumaban ${money(suma, currency)}, que es lo que la cuenta no movió por no `
      + 'haberlas abierto. Validar no cambia el veredicto: ninguna de éstas tiene real con la que '
      + 'medirse.'
    : '';
}

function renderCurves() {
  const currency = chartContext.currency;
  const trades = globalTrades(currentResult, strategyRows);
  document.querySelector('#demo-summary').innerHTML = summaryMarkup(trades.demo, currency, trades.pending);
  document.querySelector('#real-summary').innerHTML = summaryMarkup(trades.real, currency);
  const openReal = strategyRows.reduce((total, group) => total + group.openReal.length, 0);
  document.querySelector('#global-count').textContent = [
    `${trades.paired} EMPAREJADAS`,
    openReal ? `${openReal} SIN CERRAR, FUERA` : '',
    trades.extras ? `${trades.extras} SIN PAREJA` : '',
  ].filter(Boolean).join(' · ');
  renderChart('global-chart', trades.demo, trades.real);
  const active = Math.max(0, [...document.querySelectorAll('[data-strategy-key].active')]
    .map(button => Number(button.dataset.strategyKey))[0] || 0);
  document.querySelector('#strategy-count').textContent = `${strategyRows.length} ESTRATEGIA${strategyRows.length === 1 ? '' : 'S'}`;
  document.querySelector('#strategy-list').innerHTML = strategyRows.map(strategyButton).join('');
  if (strategyRows.length) selectStrategy(Math.min(active, strategyRows.length - 1));
  else document.querySelector('#strategy-chart').innerHTML = '<p class="audit-analysis-empty">No hay estrategias en este resultado.</p>';
  renderReproduction();
  renderUnaccounted();
  renderUnlinkedTester();
  renderSimulationNotice();
}

function render(result) {
  currentResult = result;
  document.querySelector('#open-non-counting').hidden = result.analysis?.analysed_by !== 'manager';
  const currency = result.account?.currency || 'EUR';
  chartContext = {currency, window: periodWindow(result)};
  const mode = modeLabels[result.portfolio_type] || result.portfolio_type || 'sin modo';
  const alias = portfolioAlias ? ` · ${portfolioAlias}` : '';
  document.title = `Análisis auditoría #${result.portfolio_id || ''}${alias} · MT5 Manager`;
  document.querySelector('#analysis-title').textContent = `Portafolio #${result.portfolio_id || '—'}${alias} · ${mode}`;
  document.querySelector('#analysis-subtitle').textContent = `${result.account?.login || 'Cuenta real'} · ${result.account?.server || 'servidor no informado'} · periodo ${auditedPeriod(result)}`;
  strategyRows = strategyGroups(result);
  reproductionRows = LiveAuditReproduction.withSummaryGroups(
    strategyRows, result.comparison_detail, result.strategy_artifacts,
  );
  strategySummaries = Object.fromEntries(
    (result.comparison_detail?.strategy_summary || []).map(row => [String(row.strategy), row]),
  );
  renderCurves();
  document.querySelector('#analysis-main').hidden = false;
}

const verdictTone = {
  degraded: 'bad', warning: 'warn', normal: 'good', better: 'good',
  insufficient: 'info', no_trades: 'info', no_history: 'info', no_dispersion: 'info',
};
const verdictLabels = {
  degraded: 'DEGRADA', warning: 'AVISO', normal: 'NORMAL',
  better: 'MEJOR QUE EL HISTÓRICO', insufficient: 'INSUFICIENTE',
  no_trades: 'SIN OPERACIONES', no_history: 'SIN HISTÓRICO',
  no_dispersion: 'SIN DISPERSIÓN HISTÓRICA',
};
const verdictHelp = {
  degraded: 'Revisar o sustituir antes de seguir: hay evidencia de deterioro frente a su histórico.',
  warning: 'Mantener en vigilancia; aún no hay base suficiente para cambiarla.',
  crossed: 'Cruza el umbral pero la evidencia aún no basta para retirarla: vigílala y confirma en la próxima auditoría.',
  normal: 'La media por operación está dentro de su rango habitual.',
  better: 'La media por operación supera la de su histórico.',
  insufficient: 'No cambiar aún: pocas operaciones; una sola mala arrastraría la media.',
  no_trades: 'Esperar datos: la estrategia no cerró ninguna operación en el periodo.',
  no_history: 'No decidible: no hay backtest de este candidato en la memoria del agente.',
  no_dispersion: 'No decidible: el histórico no guarda SQN para medir su variación normal.',
};

function atHistoryLot(value, currency) {
  return value === null || value === undefined ? '—' : money(value, currency, 4);
}

function sigmaText(value) {
  return `${value > 0 ? '+' : ''}${number(value, 2)} σ`;
}

// La serie acumulada diluye: un año bueno tapa un mes roto, y cada semana que
// pasa lo tapa más. Por eso el servidor mide también los últimos seis meses y
// la fila enseña las dos cifras; si la que decide es la reciente, se dice.
function recentNote(row) {
  const recent = row.recent;
  if (!recent || recent.deviations === null || recent.deviations === undefined) return '';
  return `<small>últimos 6 meses: ${escapeHtml(sigmaText(recent.deviations))}`
    + ` · ${escapeHtml(recent.trades)} operaciones</small>`;
}

function deviationCell(row) {
  if (row.deviations === null || row.deviations === undefined) {
    return row.difference_pct === null || row.difference_pct === undefined
      ? `—${recentNote(row)}`
      : `<small>${escapeHtml(number(row.difference_pct, 0))} % frente a la media</small>${recentNote(row)}`;
  }
  const percent = row.difference_pct === null || row.difference_pct === undefined
    ? '' : `<small>${escapeHtml(number(row.difference_pct, 0))} % frente a la media</small>`;
  return `<strong>${escapeHtml(sigmaText(row.deviations))}</strong>${percent}${recentNote(row)}`;
}

// El recuento esperado sale del ritmo histórico. Cuando se despega mucho, la
// estrategia no está operando como solía aunque cada operación rinda igual, y
// eso es un hallazgo distinto del veredicto de rendimiento.
function tradesCell(row) {
  const expected = row.expected_trades;
  if (expected === null || expected === undefined) return `<strong>${escapeHtml(row.trades)}</strong>`;
  const ratio = expected > 0 ? row.trades / expected : null;
  const off = ratio !== null && (ratio > 2 || ratio < 0.5);
  return `<strong>${escapeHtml(row.trades)}</strong><small${off ? ' class="degradation-off"' : ''}>`
    + `${escapeHtml(number(expected, 1))} esperadas por su ritmo</small>`;
}

function historyCell(row, currency) {
  const history = row.history;
  if (!history) return '<small>Sin backtest guardado</small>';
  const months = history.active_months ? `${number(history.active_months, 0)} meses` : 'periodo no informado';
  return `<strong>${escapeHtml(number(history.trades, 0))} operaciones</strong>`
    + `<small>${escapeHtml(months)} · PF ${escapeHtml(number(history.profit_factor, 2))} · SQN ${escapeHtml(number(history.sqn, 2))}</small>`
    + `<small>media ${escapeHtml(atHistoryLot(row.history_at_reference_lot, currency))} por operación a ${escapeHtml(number(row.reference_lot, 8))} lotes</small>`;
}

// Un cruce de −2 σ no prueba por sí solo que la estrategia cambió: el backtest
// tiene cola izquierda y rachas, se comparan todas las estrategias del
// portafolio a la vez y se vuelve a mirar cada semana. El servidor manda en
// `evidence` lo que ese cruce vale de verdad —ver
// `live_audit_degradation_evidence`— y aquí se cuenta entero, porque esconder
// el cruce sería el error contrario a retirar la estrategia por él.
function percentText(value) {
  if (value === null || value === undefined) return '—';
  if (value > 0 && value < 0.001) return 'menos del 0,1 %';
  return `${number(value * 100, 2)} %`;
}

function windowsText(windows) {
  return `${number(windows.worse, 0)} de ${number(windows.windows, 0)} tramos consecutivos`
    + ` del propio backtest fueron iguales o peores (${percentText(windows.p)}). `;
}

function evidenceNote(row) {
  const evidence = row.evidence;
  if (!evidence || !evidence.crossed) return '';
  const text = (evidence.windows ? windowsText(evidence.windows) : '')
    + `Mirando la serie en cada auditoría, lo observado vale ${percentText(evidence.sequential_p)}. `
    + `El listón es ${percentText(evidence.required)}: ${percentText(evidence.alpha)} repartido `
    + `entre las ${number(evidence.compared, 0)} estrategias que se comparan a la vez. `
    + (evidence.confirmed
      ? 'Las dos pruebas lo confirman.'
      : 'Por eso se queda en aviso y no en DEGRADA.');
  return `<small class="degradation-off">${escapeHtml(text)}</small>`;
}

// El beneficio medio es carísimo de medir: distinguir +0,77 € de 0 por
// operación pide unas 600 operaciones, que al ritmo real son años. El recuento
// no: que una estrategia opere la mitad se ve en dos meses. Por eso «opera
// menos de lo que solía» se cuenta aparte del veredicto, y no en vez de él.
function rateNote(row) {
  const rate = row.rate;
  if (!rate || !rate.flagged) return '';
  const windows = rate.windows || {};
  const text = `Opera mucho menos de lo que solía: ${number(rate.observed, 0)} operaciones`
    + ` en ${number(rate.days, 0)} días contra ${number(rate.expected, 1)} esperadas por su`
    + ` ritmo histórico. Sólo ${number(windows.worse, 0)} de ${number(windows.windows, 0)}`
    + ` tramos de esa duración del propio backtest fueron tan flojos`
    + ` (${percentText(windows.p)}). Que haya dejado de operar también es dejar de ser`
    + ` la estrategia que se eligió.`;
  return `<small class="degradation-off">${escapeHtml(text)}</small>`;
}

// La casilla de esta tabla. La lleva lo que avisa de algo —el veredicto, el
// ritmo o una señal del tester—, lo que avisó en una auditoría anterior y la
// fila que conserva su marca, o no habría forma de retirarla. Los tres casos
// los decide el servidor (`reviewable`, `previous_warning` y `reviewed`); aquí
// sólo se pintan.
function degradationReviewNote(row) {
  const mark = row.review && row.review.at ? row.review : null;
  if (row.reviewed) {
    const since = reviewDate(mark && mark.at);
    return `<small>Revisada${
      since ? ` desde el ${escapeHtml(since)}` : ''}.</small>`;
  }
  if (mark) return '<small class="degradation-off">Hay una señal nueva o ha empeorado desde tu revisión.</small>';
  return row.reviewable ? '' : `<small>Ahora no avisa. Avisó en la auditoría hasta el ${escapeHtml(reviewDate(row.previous_warning))}.</small>`;
}

function degradationReviewCell(row) {
  if (!row.reviewable && !row.previous_warning && !row.reviewed) {
    return '<td class="audit-analysis-review"><small>—</small></td>';
  }
  return `<td class="audit-analysis-review"><label><input type="checkbox"
    data-degradation-review="${escapeHtml(row.strategy)}"${
    row.reviewed ? ' checked' : ''}><span>Validada</span></label>${
    degradationReviewNote(row)}</td>`;
}

// La marca se construye con lo que la fila tiene **ahora**, así que por
// construcción la tapa: marcar y desmarcar no necesita volver a pedir el
// informe, que abre la memoria UBS del agente. En la carga siguiente vuelve a
// decidir el servidor.
async function toggleDegradationReview(row, checked) {
  const mark = checked ? {
    verdict: row.review_level || '',
    deviations: row.deviations == null ? null : Number(row.deviations),
    slow: Boolean(row.review_slow),
    findings: row.review_findings || {},
    at: new Date().toISOString(),
  } : null;
  try {
    const saved = await LiveAuditReproduction.saveReview(
      degradationReviewsUrl, row.strategy, mark, 'reviewed_degradation_strategies',
    );
    row.review = saved[row.strategy] || {};
    row.reviewed = Boolean(saved[row.strategy]);
    showAnalysisError('');
  } catch (error) {
    showAnalysisError(`No se pudo guardar la validación: ${error.message}`);
  } finally {
    renderDegradation(degradationReport);
  }
}

function testerValleyCell(valley, currency) {
  const cell = '<td class="audit-analysis-valleys" data-caption="Peor caída del tester">';
  if (valley?.depth == null) return `${cell}<small>Sin caída medible</small></td>`;
  const depths = valley.historical_depths;
  const history = depths == null ? 'Valles históricos no disponibles'
    : `Peor caída del histórico: ${money(depths[0] ?? 0, currency)}`;
  const comparable = valley.comparable;
  const frequency = comparable && valley.depth > 0
    ? `<small>${number(comparable.depth_at_least_as_high, 0)} de ${number(comparable.count, 0)} tramos cayeron tanto o más.</small>` : '';
  const dates = valley.started_at && valley.depth > 0
    ? `<small>${escapeHtml(spanLabel(valley.started_at, valley.trough_at))} hasta el fondo.</small>` : '';
  const recovery = valley.trough_at && valley.depth > 0
    ? `<small>${valley.recovered_at ? `Recuperó el máximo el ${escapeHtml(dateLabel(valley.recovered_at))}`
      : 'Seguía por debajo de ese máximo al cierre del periodo auditado.'}</small>` : '';
  return `${cell}<strong>${escapeHtml(money(valley.depth, currency))}</strong>`
    + `<small>${escapeHtml(history)}</small>${frequency}${dates}${recovery}</td>`;
}

function testerNetCell(valley, currency) {
  const cell = '<td class="audit-analysis-valleys" data-caption="Neto del tester">';
  if (valley?.net == null) return `${cell}<small>Sin neto comparable</small></td>`;
  const comparable = valley.comparable;
  const reference = comparable
    ? `<small>Neto habitual: ${escapeHtml(money(comparable.median_net, currency))}</small>`
      + `<small>${number(comparable.net_at_least_as_low, 0)} de ${number(comparable.count, 0)} tramos rindieron igual o peor.</small>`
    : '<small>Sin suficientes tramos de referencia.</small>';
  return `${cell}<strong>${escapeHtml(money(valley.net, currency))}</strong>`
    + `<small>A ${number(valley.lot, 8)} ${valley.lot === 1 ? 'lote' : 'lotes'}</small>${reference}</td>`;
}

const {historicalDecision, historicalRank} = LiveAuditReproduction;

function missingEvidenceAction(row) {
  if (!row.trades || row.verdict === 'insufficient') return 'Espera más operaciones del tester.';
  if (!row.history || row.tester_valley?.historical_depths == null) {
    return 'Comprueba que esté disponible el backtest histórico.';
  }
  if (!row.tester_valley?.comparable) {
    return 'Hace falta un histórico más largo o una muestra con cierres y lotes comparables.';
  }
  return 'Comprueba que el histórico incluya los datos necesarios para comparar el rendimiento.';
}

function historicalDecisionCell(row) {
  const [label, tone, action] = historicalDecision(row);
  return `<td class="audit-history-decision"><span class="degradation-status ${tone}">${label}</span>`
    + `<div>${escapeHtml(action || missingEvidenceAction(row))}</div></td>`;
}

function degradationRow(row, currency) {
  const crossed = row.verdict === 'warning' && row.evidence?.crossed;
  const tone = verdictTone[row.verdict] || '';
  const label = crossed ? 'AVISO FUERTE' : (verdictLabels[row.verdict] || row.verdict);
  const evidence = row.decided === 'recent' ? row.recent : row;
  const help = (crossed ? verdictHelp.crossed : (verdictHelp[row.verdict] || ''))
    + (row.decided === 'recent' ? ' El deterioro se detectó en los últimos seis meses.'
      : row.recent?.verdict === 'warning' ? ' Los últimos seis meses muestran una señal de rendimiento bajo.' : '');
  const name = row.strategy_set && row.strategy_set !== row.strategy
    ? `${row.strategy_set} · ${row.strategy}` : row.strategy;
  return `<tr${strategyRowClass(row.strategy)}>
    ${strategyHeading(row.strategy, row.symbol, name)}
    ${historicalDecisionCell(row)}
    ${testerNetCell(row.tester_valley, currency)}
    ${testerValleyCell(row.tester_valley, currency)}
    <td data-caption="Operaciones">${tradesCell(row)}</td>
    <td><details class="audit-history-evidence"><summary>Ver evidencia</summary>
      <small>PnL medio al lote histórico de ${number(row.reference_lot, 8)} lotes</small>
      <small>Tester acumulado ${escapeHtml(atHistoryLot(row.observed_at_reference_lot, currency))} · histórico ${escapeHtml(atHistoryLot(row.history_at_reference_lot, currency))} por operación</small>
      ${deviationCell(row)}
      ${historyCell(row, currency)}
      <span class="degradation-status ${tone}">${escapeHtml(label)}</span><small>${escapeHtml(help)}</small>${evidenceNote(evidence)}${rateNote(row)}
    </details></td>
    ${degradationReviewCell(row)}
  </tr>`;
}

function renderDegradation(report) {
  degradationReport = report;
  const rows = [...(report.strategies || [])].sort((a, b) => historicalRank(a) - historicalRank(b));
  const pending = rows.filter(row => !row.reviewed);
  const currency = chartContext.currency;
  document.querySelector('#minimum-trades').textContent = number(report.minimum_trades, 0);
  renderAccumulatedNote(report.accumulated);
  const markup = rows.map(row => degradationRow(row, currency)).join('') + unmeasuredExclusionRows(rows, 7);
  document.querySelector('#degradation-body').innerHTML = markup
    || '<tr><td colspan="7" class="audit-analysis-empty">No hay estrategias que comparar en este resultado.</td></tr>';
  renderHistoricalCounts(pending, rows.length - pending.length);
}

function renderHistoricalCounts(rows, reviewed) {
  const counts = {bad: 0, warn: 0, info: 0, good: 0};
  rows.forEach(row => counts[historicalDecision(row)[1]]++);
  const badge = document.querySelector('#degradation-count');
  badge.textContent = [
    counts.bad ? `${counts.bad} PRIORITARIAS` : '',
    counts.warn ? `${counts.warn} EN VIGILANCIA` : '',
    counts.info ? `${counts.info} SIN CONCLUSIÓN` : '',
    counts.good ? `${counts.good} EN SEGUIMIENTO HABITUAL` : '',
    reviewed ? `${reviewed} ${reviewed === 1 ? 'VALIDADA' : 'VALIDADAS'}` : '',
  ].filter(Boolean).join(' · ') || 'SIN DATOS';
  badge.className = `badge ${counts.bad ? 'failed' : counts.warn ? 'pending' : 'idle'}`;
}

// De dónde sale la muestra acumulada. Sin decirlo, una fila con 40
// operaciones donde el periodo sólo tuvo tres se lee como un error.
function renderAccumulatedNote(accumulated) {
  const note = document.querySelector('#degradation-accumulated');
  if (!note) return;
  if (!accumulated || !accumulated.audits) {
    note.textContent = 'Todavía sólo cuenta esta auditoría: la serie empieza a acumular en cuanto termine la siguiente.';
    return;
  }
  const inherited = accumulated.inherited || [];
  note.textContent = [
    `Acumulado sobre ${accumulated.audits} auditoría${accumulated.audits === 1 ? '' : 's'}`,
    spanLabel(accumulated.since, accumulated.until),
    accumulated.days ? `${number(accumulated.days, 0)} días auditados en total` : '',
    (accumulated.portfolios || []).length > 1
      ? `carteras ${accumulated.portfolios.map(id => `#${id}`).join(', ')}` : '',
    inherited.length
      ? `incluye el histórico de ${inherited.map(id => `#${id}`).join(', ')}, que ya no se audita pero comparte estrategias`
      : '',
  ].filter(Boolean).join(' · ') + '.';
}

function degradationUnavailable(message) {
  document.querySelector('#degradation-body').innerHTML =
    unmeasuredExclusionRows([], 7)
    + '<tr><td colspan="7" class="audit-analysis-empty">No se pudo leer el histórico de las estrategias.</td></tr>';
  const warning = document.querySelector('#degradation-warning');
  warning.hidden = false;
  warning.textContent = `La memoria del agente no contestó: ${message}`;
  document.querySelector('#degradation-count').textContent = 'SIN HISTÓRICO';
}

// Va en su propia petición y después de pintar las curvas: abre la base del
// agente, que puede estar ocupada, y una pantalla a medias es peor que una
// tabla que llega tarde.
async function loadDegradation() {
  const url = `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/strategy-history`;
  try {
    const report = await jsonResponse(await fetch(url, {cache: 'no-store'}));
    portfolioValleys = report.portfolio_valleys || {};
    renderDegradation(report);
  } catch (error) {
    portfolioValleys = {};
    degradationUnavailable(error.message);
  }
  renderReproduction();
  renderHistoryTable();
}

async function loadAnalysis() {
  if (!nodeId || !auditId) throw new Error('Faltan el nodo o el identificador de auditoría en la URL.');
  const data = await jsonResponse(await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}`, {cache: 'no-store'}));
  const state = data.audit || data;
  const result = state.last_result;
  // El veredicto lo calcula el manager al leer. Si no pudo, hay que decirlo:
  // «todavía no hay auditoría» sería falso cuando el nodo sí la ejecutó.
  if (!result && state.analysis_error) {
    throw new Error(`El manager no pudo analizar esta ejecución: ${state.analysis_error}`);
  }
  if (!result) throw new Error('Esta auditoría todavía no tiene un resultado que analizar.');
  const [storedLots, storedReviews, storedUnpaired, portfolio] = await Promise.all([
    readOverrides(), readReviews(), readUnpairedReviews(), LiveAuditReproduction.portfolioAuditDetails(nodeId, result),
  ]);
  if (!comparisonRows(result).length && !result.comparison_detail?.strategy_summary?.length
    && !portfolio.excluded.size) {
    throw new Error('Esta ejecución no guardó la comparación operación por operación, así que no hay con qué derivar las curvas. Vuelve a ejecutar la auditoría con el motor actual.');
  }
  excludedStrategies = portfolio.excluded;
  portfolioAlias = portfolio.alias;
  lotOverrides = storedLots;
  reviews = storedReviews;
  unpairedReviews = storedUnpaired;
  reconciliationUploads = data.reconciliation_uploads || {};
  pairSources = data.reconciliation_pair_sources || {};
  render(result);
  // La tabla del histórico carga por su cuenta al abrir la página, así que
  // llega antes que los lotes guardados y los pintaría sin la casilla que
  // manda. Se le dice que se repinte en cuanto se sabe cuál es.
  renderHistoryTable();
  await loadDegradation();
  document.querySelector('#analysis-loading').hidden = true;
}

function lotInput(group, side) {
  const override = overrideFor(group.strategy, side);
  const executed = side === 'demo' ? group.demoLots : group.realLots;
  const placeholder = executed.length === 1 ? number(executed[0], 8)
    // Sin el «varios:» de antes: con dos lotes ya no cabía en el campo y se
    // cortaba a media cifra —«varios: 0,03 · 0,0»—, que es peor que no decir
    // nada. La lista sola tiene la misma estructura con uno o con quince,
    // porque `lotList` resume por encima de tres.
    : executed.length ? lotList(executed) : 'sin operaciones';
  const disabled = executed.length ? '' : ' disabled';
  const automatic = side === 'demo' ? autolotLots(group) : [];
  const nearby = side === 'demo' ? scaledBySource(group, 'nearby_real') : 0;
  const estimated = side === 'demo' ? scaledBySource(group, 'autolot') : 0;
  const automaticNote = automatic.length
    ? `<small class="lots-autolot-note">lote real ${escapeHtml(lotList(automatic))}${nearby ? ` · ${escapeHtml(nearby)} por cercanía temporal` : ''}${estimated ? ` · ${escapeHtml(estimated)} por autolote` : ''}</small>` : '';
  return `<td><input type="number" min="0" step="0.01" inputmode="decimal"
    data-lot-strategy="${escapeHtml(group.strategy)}" data-lot-side="${side}"
    value="${override === null ? '' : override}" placeholder="${escapeHtml(placeholder)}"
    aria-label="Lote ${side} de ${escapeHtml(group.symbol)}"${disabled}>
    <small>ejecutado ${escapeHtml(lotList(executed))}</small>${automaticNote}</td>`;
}

// Son casillas y no botones de radio porque «ninguna» tiene que poder
// alcanzarse con el ratón: un grupo de radio no se desmarca una vez marcado, y
// sin marca es justo como se ve lo que cada parte ejecutó. La exclusión la
// impone este par de líneas, no el navegador.
const LEAD_BOXES = {tester: '#lots-lead-demo', autolot: '#lots-lead-real'};

function leadBox(mode) {
  return document.querySelector(LEAD_BOXES[mode]);
}

function showDialogMode() {
  Object.keys(LEAD_BOXES).forEach(mode => {
    leadBox(mode).checked = lotOverrides.$mode === mode;
  });
}

function readDialogMode() {
  return Object.keys(LEAD_BOXES).find(mode => leadBox(mode).checked) || '';
}

function openLotsDialog() {
  const body = document.querySelector('#lots-body');
  body.innerHTML = strategyRows.length ? strategyRows.map(group => `<tr>
    <th><strong>${escapeHtml(group.symbol)}</strong><small>${escapeHtml(group.label)}</small><small>${escapeHtml(group.demo.length)} demo · ${escapeHtml(group.real.length)} real</small></th>
    ${lotInput(group, 'demo')}${lotInput(group, 'real')}
  </tr>`).join('') : '<tr><td colspan="3" class="audit-analysis-empty">No hay estrategias en este resultado.</td></tr>';
  const extras = unmatchedReals(currentResult).length;
  const automatic = strategyRows.reduce((total, group) => total + autolotTrades(group), 0);
  const totalDemo = strategyRows.reduce((total, group) => total + group.demo.length, 0);
  const fromReal = strategyRows.reduce((total, group) => total + scaledBySource(group, 'real'), 0);
  const nearby = strategyRows.reduce((total, group) => total + scaledBySource(group, 'nearby_real'), 0);
  const estimated = strategyRows.reduce((total, group) => total + scaledBySource(group, 'autolot'), 0);
  const declared = strategyRows.reduce((total, group) => total + scaledBySource(group, 'schedule'), 0);
  const button = document.querySelector('#lots-autolot');
  button.disabled = !automatic;
  button.title = automatic
    ? `Llevar ${automatic} de ${totalDemo} operaciones demo al lote de la cuenta real: ${fromReal} al de su pareja, ${nearby} al real observado más próximo, ${estimated} al autolote y ${declared} al tramo vigente.`
    : 'Este resultado no tiene lotes reales observados ni cálculos de lote con los que escalar.';
  const pairedReals = strategyRows.reduce(
    (total, group) => total + group.real.filter(row => Number(row.scale_volume) > 0).length, 0,
  );
  const totalReal = strategyRows.reduce((total, group) => total + groupRealTrades(group).length, 0);
  document.querySelector('#lots-caveat').textContent = [
    automatic ? `La cuenta real lleva la batuta cuando marcas su columna: ${fromReal} de ${totalDemo} operaciones demo se escalan al lote que ejecutó su pareja real.` : '',
    nearby ? `Las ${nearby} sin pareja usan el lote de la operación emparejada más cercana en el tiempo de la misma estrategia.` : '',
    estimated ? `Las ${estimated} sin referencia real usan el autolote calculado para su apertura.` : '',
    declared ? `Otras ${declared} sin referencia real usan el lote declarado vigente en su fecha.` : '',
    totalDemo > automatic ? `Las ${totalDemo - automatic} sin ninguna referencia real conservan su propio lote demo.` : '',
    pairedReals ? `Marcada la del tester, manda el backtest: ${pairedReals} de ${totalReal} operaciones reales bajan al lote con el que su pareja abrió, y la demo se queda como corrió.` : '',
    'El PnL se reescala en proporción al lote, así que da por supuesto que el mismo precio se habría llenado con cualquier tamaño: no modela deslizamiento, margen ni stop out.',
    extras ? `Las ${extras} reales sin pareja nunca se reescalan, se marque la columna que se marque: no hay pareja del tester de la que copiar el lote, y lo que la cuenta ejecutó es un hecho.` : '',
  ].filter(Boolean).join(' ');
  showDialogMode();
  document.querySelector('#lots-dialog').showModal();
}

function readDialogLots() {
  const next = {};
  document.querySelectorAll('[data-lot-strategy]').forEach(input => {
    const value = Number(input.value);
    if (input.value.trim() === '' || !Number.isFinite(value) || value < 0) return;
    const strategy = input.dataset.lotStrategy;
    next[strategy] = {...next[strategy], [input.dataset.lotSide]: value};
  });
  return next;
}

// Guardar y pintar no pueden quedar a medias: si el manager rechaza el
// escalado, la pantalla vuelve al anterior en vez de enseñar unas curvas que
// nadie más va a ver.
async function applyLots(overrides) {
  const previous = lotOverrides;
  lotOverrides = overrides;
  renderCurves();
  renderHistoryTable();
  try {
    await writeOverrides(lotOverrides);
    showAnalysisError('');
  } catch (error) {
    lotOverrides = previous;
    renderCurves();
    renderHistoryTable();
    showAnalysisError(`No se pudo guardar el escalado de lotes: ${error.message}`);
  }
}

document.querySelector('#open-lots').addEventListener('click', openLotsDialog);
document.querySelector('#lots-close').addEventListener('click', () => document.querySelector('#lots-dialog').close());
document.querySelector('#lots-cancel').addEventListener('click', () => document.querySelector('#lots-dialog').close());
document.querySelector('#lots-reset').addEventListener('click', () => {
  applyLots({});
  document.querySelector('#lots-dialog').close();
});
document.querySelector('#lots-autolot').addEventListener('click', () => {
  applyLots({$mode: 'autolot'});
  document.querySelector('#lots-dialog').close();
});
Object.keys(LEAD_BOXES).forEach(mode => {
  leadBox(mode).addEventListener('change', event => {
    if (!event.target.checked) return;
    Object.keys(LEAD_BOXES).filter(other => other !== mode)
      .forEach(other => { leadBox(other).checked = false; });
  });
});
document.querySelector('#lots-apply').addEventListener('click', () => {
  const mode = readDialogMode();
  applyLots(mode ? {...readDialogLots(), $mode: mode} : readDialogLots());
  document.querySelector('#lots-dialog').close();
});
document.querySelector('#simulation-notice').addEventListener('click', event => {
  if (event.target.id === 'simulation-reset') applyLots({});
});

function bytesToBase64(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunk) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunk));
  }
  return btoa(binary);
}

// El veredicto lo calcula el manager al leer, así que cambiar la atribución no
// basta: hay que guardarla en el uso y volver a pedir el análisis. Las dos
// cosas van en una sola llamada —`.../attribution` devuelve el resultado ya
// recalculado— para que no pueda quedarse guardado sin repintar ni repintado
// sin guardar. Añadir y quitar hacen el mismo viaje.
async function changeCriterion(criterion, change) {
  const state = await jsonResponse(await fetch(
    `/api/nodes/${encodeURIComponent(nodeId)}/live-audits/${encodeURIComponent(auditId)}/${criterion}`,
    {method: 'POST', headers: {'Content-Type': 'application/json'},
     body: JSON.stringify(change)},
  ));
  const result = (state.audit || state).last_result;
  if (!result) {
    throw new Error((state.audit || state).analysis_error
      || 'El manager no devolvió el análisis recalculado.');
  }
  reconciliationUploads = state.reconciliation_uploads || {};
  pairSources = state.reconciliation_pair_sources || {};
  render(result);
  await Promise.all([
    loadDegradation(),
    criterion === 'non-counting-comments' ? window.LiveAuditHistory?.load() : undefined,
  ]);
  showAnalysisError('');
}

function changeAttribution(change) {
  return changeCriterion('attribution', change);
}

function bindNonCountingComments() {
  const dialog = document.querySelector('#non-counting-dialog');
  const fields = document.querySelector('#non-counting-fields');
  const input = document.querySelector('#non-counting-comment');
  const submit = document.querySelector('#non-counting-submit');
  const cancel = document.querySelector('#non-counting-cancel');
  const body = document.querySelector('#non-counting-body');
  const feedback = document.querySelector('#non-counting-feedback');
  const comments = () => currentResult?.analysis?.tolerances?.non_counting_comments || [];
  let editing = null;

  function renderRules() {
    body.innerHTML = comments().map((comment, index) => `<tr>
      <th scope="row">${escapeHtml(comment)}</th>
      <td><button type="button" class="secondary" data-edit-comment="${index}">Editar</button>
      <button type="button" class="secondary" data-remove-comment="${index}">Quitar</button></td>
    </tr>`).join('') || '<tr><td colspan="2">Aún no hay comentarios guardados.</td></tr>';
  }

  function edit(comment = null) {
    editing = comment;
    input.value = comment ?? '';
    submit.textContent = comment === null ? 'Agregar' : 'Guardar';
    cancel.hidden = comment === null;
  }

  async function save(previous, comment) {
    fields.disabled = true;
    feedback.textContent = 'Actualizando el análisis…';
    try {
      await changeCriterion('non-counting-comments', {previous, comment});
      if (comment !== null || previous === editing) edit();
      renderRules();
      feedback.textContent = 'Análisis actualizado.';
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      fields.disabled = false;
      if (dialog.open) input.focus();
    }
  }

  document.querySelector('#open-non-counting').addEventListener('click', () => {
    edit();
    feedback.textContent = '';
    renderRules();
    dialog.showModal();
  });
  document.querySelector('#non-counting-close').addEventListener('click', () => dialog.close());
  cancel.addEventListener('click', () => {
    edit();
    input.focus();
  });
  body.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || fields.disabled) return;
    if ('editComment' in button.dataset) {
      edit(comments()[Number(button.dataset.editComment)]);
      input.focus();
      input.select();
    } else {
      save(comments()[Number(button.dataset.removeComment)], null);
    }
  });
  document.querySelector('#non-counting-form').addEventListener('submit', event => {
    event.preventDefault();
    if (fields.disabled) return;
    const comment = input.value.trim();
    if (comment) save(editing, comment);
    else feedback.textContent = 'Escribe el comentario de la operación.';
  });
}

bindNonCountingComments();

function manualPairsFromImport(rows) {
  const pairs = {...(currentResult?.analysis?.tolerances?.manual_pairs || {})};
  const indexed = new Map(comparisonRows(currentResult).map(row => [String(row.tester_index), row]));
  const claimed = new Map(Object.entries(pairs).map(([key, pair]) => [String(pair.position_id), key]));
  Object.entries(rows || {}).forEach(([index, positionId]) => {
    const row = indexed.get(String(index));
    if (!row || row.status !== 'missing' || !row.tester) {
      throw new Error(`El Excel relaciona T${index}, pero esa fila ya no es una operación SIN REAL de esta ejecución.`);
    }
    const key = testerPairKey(row.tester);
    const position = String(positionId || '');
    if (claimed.has(position) && claimed.get(position) !== key) {
      throw new Error(`La operación real ${position} ya corresponde a otra fila del tester.`);
    }
    pairs[key] = {position_id: position, at: new Date().toISOString()};
    claimed.set(position, key);
  });
  return pairs;
}

// El Excel de enlace corrige al auditor, así que alcanza a **cualquier** fila:
// una `Tn` ya emparejada es justo la que el usuario viene a cambiar, y ahí el
// importador de la atribución no llega porque exige que sea «SIN REAL». Un
// ticket vacío deja la fila sin real, que es lo que no se podía expresar ni por
// aquí ni por el selector.
function manualPairsFromLinkSheet(rows, source) {
  const pairs = {...(currentResult?.analysis?.tolerances?.manual_pairs || {})};
  const indexed = new Map(
    comparisonRows(currentResult).map(row => [String(row.tester_index), row]),
  );
  const at = new Date().toISOString();
  Object.entries(rows || {}).forEach(([index, cell]) => {
    const row = indexed.get(String(index));
    if (!row || !row.tester) {
      throw new Error(
        `El Excel nombra T${index}, que no es una operación del tester de esta ejecución.`,
      );
    }
    const key = testerPairKey(row.tester);
    const ticket = String(cell.ticket || '');
    // Si el Excel le da el ticket a otra fila, la que lo tenía se queda sin
    // real: es lo que el usuario está diciendo, y refusarlo no dejaría salida.
    if (ticket) {
      Object.keys(pairs).forEach(other => {
        if (other !== key && String(pairs[other].position_id || '') === ticket) {
          delete pairs[other];
        }
      });
    }
    pairs[key] = {position_id: ticket, at, note: String(cell.note || ''), source};
  });
  return pairs;
}

async function uploadPairs(file) {
  const button = document.querySelector('#pairs-upload');
  const label = document.querySelector('#pairs-label');
  const previous = label.textContent;
  label.textContent = 'Leyendo el Excel…';
  button.classList.add('is-busy');
  try {
    if (file.size > 700000) throw new Error('El Excel no puede superar 700 KB.');
    const content = bytesToBase64(new Uint8Array(await file.arrayBuffer()));
    const parsed = await jsonResponse(await fetch(
      `/api/nodes/${encodeURIComponent(nodeId)}/live-audit-pairs-import`,
      {method: 'POST', headers: {'Content-Type': 'application/json'},
       body: JSON.stringify({filename: file.name, content_base64: content})},
    ));
    const digest = parsed.source_sha256;
    // Sus `Tn` nombran filas de la ejecución que había al escribirlo, así que
    // el mismo fichero no se reaplica: antes hay que quitarlo.
    const known = digest in pairSources;
    if (known && reconciliationUploads['manual-pairs']?.[digest]) {
      throw new Error('Ese Excel ya está aplicado. Para volver a aplicarlo, quítalo antes de la lista.');
    }
    label.textContent = 'Recalculando la auditoría…';
    await changeCriterion('manual-pairs', {
      ...(known ? {} : {manual_pairs: manualPairsFromLinkSheet(parsed.rows, digest)}),
      pair_source: {source_sha256: digest, source_name: parsed.source_name},
      content_base64: content,
    });
  } finally {
    label.textContent = previous;
    button.classList.remove('is-busy');
    document.querySelector('#pairs-file').value = '';
  }
}

// Guardar el tramo y repintar es el mismo viaje que la atribución, y por el
// mismo motivo: el criterio vive en el manager y se aplica al leer, así que
// guardado sin repintar o repintado sin guardar son dos medias verdades.
function changeLotSchedule(schedule) {
  return changeCriterion('real-lot-schedule', {real_lot_schedule: schedule});
}

async function uploadAttribution(file) {
  const button = document.querySelector('#attribution-upload');
  // El rótulo es un `span` aparte a propósito: el `input` es hijo del `label`,
  // así que escribir en su `textContent` lo borraría y la subida funcionaría
  // una sola vez.
  const label = document.querySelector('#attribution-label');
  const previous = label.textContent;
  label.textContent = 'Leyendo el Excel…';
  button.classList.add('is-busy');
  try {
    if (file.size > 700000) throw new Error('El Excel no puede superar 700 KB.');
    const content = bytesToBase64(new Uint8Array(await file.arrayBuffer()));
    const parsed = await jsonResponse(await fetch(
      `/api/nodes/${encodeURIComponent(nodeId)}/live-audit-attribution-import`,
      {method: 'POST', headers: {'Content-Type': 'application/json'},
       body: JSON.stringify({filename: file.name, content_base64: content})},
    ));
    label.textContent = 'Recalculando la auditoría…';
    const importedPairs = parsed.manual_pair_rows || {};
    await changeAttribution({
      real_attribution: parsed.real_attribution,
      content_base64: content,
      ...(Object.keys(importedPairs).length
        ? {manual_pairs: manualPairsFromImport(importedPairs)} : {}),
    });
  } finally {
    label.textContent = previous;
    button.classList.remove('is-busy');
    // Vaciarlo deja volver a elegir el mismo fichero: sin esto, repetir la
    // subida tras corregir el Excel no dispararía `change`.
    document.querySelector('#attribution-file').value = '';
  }
}

// Mismo viaje que la atribución: se lee el documento, se guarda la tabla y
// vuelve el análisis rehecho. Sustituye a la guardada en vez de acumular —es
// un solo documento, y subir la versión corregida tiene que poder quitar una
// fila, no sólo añadirlas.
async function uploadCommentLinks(file) {
  const button = document.querySelector('#comment-links-upload');
  const label = document.querySelector('#comment-links-label');
  const previous = label.textContent;
  label.textContent = 'Leyendo el documento…';
  button.classList.add('is-busy');
  try {
    if (file.size > 700000) throw new Error('El documento no puede superar 700 KB.');
    const content = bytesToBase64(new Uint8Array(await file.arrayBuffer()));
    const parsed = await jsonResponse(await fetch(
      `/api/nodes/${encodeURIComponent(nodeId)}/live-audit-comment-links-import`,
      {method: 'POST', headers: {'Content-Type': 'application/json'},
       body: JSON.stringify({filename: file.name, content_base64: content})},
    ));
    label.textContent = 'Recalculando la auditoría…';
    await changeCriterion('comment-links', {
      comment_links: parsed.comment_links,
      content_base64: content,
    });
  } finally {
    label.textContent = previous;
    button.classList.remove('is-busy');
    document.querySelector('#comment-links-file').value = '';
  }
}

document.querySelector('#comment-links-file').addEventListener('change', event => {
  const file = event.target.files?.[0];
  if (file) uploadCommentLinks(file).catch(error => showAnalysisError(error.message));
});

document.querySelector('#comment-links-source').addEventListener('click', event => {
  if (!event.target.closest('[data-clear-comment-links]')) return;
  if (!window.confirm(
    '¿Quitar la tabla de comentarios de este uso? Las reales que enlazaba vuelven a '
    + 'quedar sin dueño y las parejas que salían de ella se deshacen.',
  )) return;
  event.target.disabled = true;
  changeCriterion('comment-links', {comment_links: null}).catch(error => {
    event.target.disabled = false;
    showAnalysisError(error.message);
  });
});

document.querySelector('#attribution-file').addEventListener('change', event => {
  const file = event.target.files?.[0];
  if (file) uploadAttribution(file).catch(error => showAnalysisError(error.message));
});

document.querySelector('#pairs-file').addEventListener('change', event => {
  const file = event.target.files?.[0];
  if (file) uploadPairs(file).catch(error => showAnalysisError(error.message));
});

document.querySelector('#pair-sources').addEventListener('click', event => {
  const remove = event.target.closest('[data-remove-pair-source]');
  if (!remove) return;
  if (!window.confirm(
    'Se quitará ese Excel y los enlaces que puso: esas filas vuelven a lo que decida el auditor. ¿Seguir?',
  )) return;
  remove.disabled = true;
  changeCriterion('manual-pairs', {remove_source: remove.dataset.removePairSource}).catch(error => {
    remove.disabled = false;
    showAnalysisError(error.message);
  });
});

// Delegado: la lista se repinta con cada recálculo, así que escuchar en los
// botones dejaría los oyentes colgando del marcado viejo.
document.querySelector('#attribution-controls').addEventListener('click', event => {
  const remove = event.target.closest('[data-remove-source]');
  const clear = event.target.closest('[data-clear-attribution]');
  if (!remove && !clear) return;
  const change = clear ? {clear: true} : {remove_source: remove.dataset.removeSource};
  const question = clear
    ? '¿Quitar toda la atribución guardada de este uso? Las reales vuelven a quedar sin explicar.'
    : 'Se quitará ese Excel y sólo las operaciones que dijo. ¿Seguir?';
  if (!window.confirm(question)) return;
  const button = clear || remove;
  button.disabled = true;
  changeAttribution(change)
    .catch(error => showAnalysisError(error.message))
    .finally(() => { button.disabled = false; });
});

// Delegado sobre el cuerpo de la tabla, que se repinta entero con cada
// recálculo: oyentes colgados de cada botón se quedarían en el marcado viejo.
document.querySelector('#unaccounted-body').addEventListener('click', event => {
  const button = event.target.closest('[data-schedule-lot]');
  if (!button) return;
  const strategy = String(
    button.parentElement.querySelector('[data-schedule-pick]')?.value || '',
  );
  const lot = Number(button.dataset.scheduleLot);
  const from = button.dataset.scheduleFrom;
  if (!strategy || !(lot > 0) || !from) return;
  if (!window.confirm(
    `Desde ${dateTime(from)}, ${strategyLabel(strategy)} pasa a operar ${number(lot, 4)} `
    + 'en la cuenta real. Lo anterior a esa fecha se sigue midiendo con el lote de antes. '
    + '¿Guardar y recalcular la auditoría?',
  )) return;
  const schedule = storedLotSchedule();
  const next = {...schedule, [strategy]: [...(schedule[strategy] || []), {from, lot}]};
  button.disabled = true;
  changeLotSchedule(next).catch(error => {
    button.disabled = false;
    showAnalysisError(error.message);
  });
});

document.querySelector('#lot-schedule-sources').addEventListener('click', event => {
  const remove = event.target.closest('[data-remove-step]');
  if (!remove) return;
  const strategy = remove.dataset.removeStep;
  const index = Number(remove.dataset.removeIndex);
  if (!window.confirm(
    'Se quitará ese tramo y la estrategia volverá al lote anterior desde esa fecha. ¿Seguir?',
  )) return;
  const schedule = storedLotSchedule();
  const steps = (schedule[strategy] || []).filter((_step, position) => position !== index);
  const next = {...schedule};
  if (steps.length) next[strategy] = steps;
  else delete next[strategy];
  remove.disabled = true;
  changeLotSchedule(next).catch(error => {
    remove.disabled = false;
    showAnalysisError(error.message);
  });
});

async function toggleReview(strategy, label, pct, checked) {
  const mark = checked ? {verdict: label, pct: Number(pct), at: new Date().toISOString()} : null;
  try {
    reviews = await LiveAuditReproduction.saveReview(reviewsUrl, strategy, mark, 'reviewed_strategies');
    showAnalysisError('');
  } catch (error) {
    showAnalysisError(`No se pudo guardar la validación: ${error.message}`);
  } finally {
    renderReproduction();
  }
}

async function toggleUnpairedReview(key, checked) {
  const mark = checked ? {at: new Date().toISOString()} : null;
  try {
    unpairedReviews = await LiveAuditReproduction.saveReview(
      unpairedReviewsUrl, key, mark, 'reviewed_unpaired_tester',
    );
    showAnalysisError('');
  } catch (error) {
    showAnalysisError(`No se pudo guardar la validación: ${error.message}`);
  } finally {
    renderUnlinkedTester();
  }
}

document.querySelector('#analysis-main').addEventListener('change', event => {
  const box = event.target.closest('[data-review], [data-unpaired-review], [data-degradation-review]');
  if (!box || box.disabled) return;
  const {review, unpairedReview, degradationReview} = box.dataset;
  if (unpairedReview) {
    box.disabled = true;
    toggleUnpairedReview(unpairedReview, box.checked);
  } else if (degradationReview) {
    const row = degradationReport?.strategies?.find(item => item.strategy === degradationReview);
    if (!row) return;
    box.disabled = true;
    toggleDegradationReview(row, box.checked);
  } else {
    const group = reproductionRows.find(item => item.strategy === review);
    if (!group) return;
    const numbers = reproductionShortfall(group);
    box.disabled = true;
    toggleReview(group.strategy, reproductionVerdict(numbers)[0], numbers.pct, box.checked);
  }
});

document.querySelector('#back-link').href = `/live_audit.html?node=${encodeURIComponent(nodeId)}`;
document.querySelector('#result-link').href = `/live_audit_result.html?node=${encodeURIComponent(nodeId)}&audit=${encodeURIComponent(auditId)}`;
document.querySelector('#strategy-list').addEventListener('click', event => {
  const button = event.target.closest('[data-strategy-key]');
  if (!button) return;
  selectStrategy(Number(button.dataset.strategyKey));
});
loadAnalysis().catch(error => {
  document.querySelector('#analysis-loading').hidden = true;
  showAnalysisError(error.message);
});
