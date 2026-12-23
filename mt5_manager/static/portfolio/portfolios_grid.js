const params = new URLSearchParams(location.search);
const nodeId = params.get('node') || '';
const scope = 'grid';
const form = document.querySelector('#portfolio-form');
const numericFields = ['capital', 'valley_dd_pct', 'dd_reserve_pct', 'top_k_per_symbol', 'max_total_candidates', 'max_sets_per_symbol', 'min_trades_2020_2026', 'max_margin_pct', 'account_leverage', 'max_open_overlap'];
const booleanFields = ['exclude_used_sets', 'use_correlation', 'require_3_positive_months_6m', 'validate_margin'];
let managerState = {proposals: []};
let portfolioData = {portfolios: [], summary: {}};
let selectedProposal = null;
let selectedId = null;
let proposalMembers = [];
let detailMembers = [];
let detailPortfolio = null;
let selectedDetailVariant = null;
let selectedDetailMembers = new Set();
let pollTimer = null;
let settingsSaveTimer = null;
let logRequestInFlight = false;
let visualStage = 0;
let visualJobId = '';
const stageCount = document.querySelectorAll('#stage-list [data-stage]').length;

const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'}[char]));
const number = (value, digits = 0) => value == null || Number.isNaN(Number(value)) ? '—' : Number(value).toLocaleString('es-ES', {minimumFractionDigits: digits, maximumFractionDigits: digits});
const setName = member => String(member?.set_name || member?.set_path || member?.set_id || 'Set sin nombre').split(/[\\/]/).pop();
const metric = (value, label, note = '', alert = false) => `<div class="detail-metric ${alert ? 'metric-alert' : ''}"><strong>${esc(value)}</strong><span>${esc(label)}</span>${note ? `<small>${esc(note)}</small>` : ''}</div>`;
const friendlyReason = value => String(value || '')
  .replace('No valid +0.01 increment found without breaking DD constraints', 'No existe otro incremento de 0,01 que respete el DD')
  .replace('No valid +0.01 increment left in the candidate pool', 'No queda ningún incremento de 0,01 en el pool')
  .replace('No valid +0.01 increment:', 'No existe otro incremento de 0,01. Bloqueado por:')
  .replace('DD limits', 'límite de DD')
  .replace('correlation limits', 'correlación entre pares')
  .replace('portfolio correlation', 'correlación con otros portafolios')
  .replace('unit/group/margin caps', 'topes de unidades/grupo/margen')
  .replace('multi-start search improved the local solution', 'la búsqueda multiarranque mejoró la combinación');

async function jsonResponse(response) {
  const text = await response.text();
  try { return text ? JSON.parse(text) : {}; } catch { return {error: text || response.statusText}; }
}

function toast(message, error = false) {
  const target = document.querySelector('#toast');
  target.textContent = message;
  target.className = error ? 'show error' : 'show';
  setTimeout(() => { target.className = ''; }, 5500);
}

function hydrate(settings = {}) {
  numericFields.forEach(key => { if (settings[key] != null && form.elements[key]) form.elements[key].value = settings[key]; });
  booleanFields.forEach(key => { if (form.elements[key]) form.elements[key].checked = Boolean(settings[key]); });
}

function formPayload() {
  const values = {scope};
  numericFields.forEach(key => { values[key] = form.elements[key].value === '' ? null : Number(form.elements[key].value); });
  booleanFields.forEach(key => { values[key] = form.elements[key].checked; });
  return values;
}

async function postManager(action, body = {}) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/${action}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({scope, ...body}),
  });
  const data = await jsonResponse(response);
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function withOverlay(title, detail, operation) {
  const overlay = document.querySelector('#save-overlay');
  document.querySelector('#save-overlay-title').textContent = title;
  document.querySelector('#save-overlay-detail').textContent = detail;
  overlay.hidden = false;
  document.body.setAttribute('aria-busy', 'true');
  try { return await operation(); }
  finally { overlay.hidden = true; document.body.removeAttribute('aria-busy'); }
}

function progressPercent(job = {}) {
  if (job.status === 'completed') return 100;
  const text = String(job.progress || '');
  let match = text.match(/Analizando set Final Tick OK\s+(\d+)\/(\d+)/i);
  if (match) return 25 + Math.min(Number(match[1]) / Math.max(Number(match[2]), 1), 1) * 35;
  match = text.match(/Optimizando .*\((\d+)\/3\)/i);
  if (match) return 60 + Math.min(Number(match[1]) / 3, 1) * 30;
  match = text.match(/^(\d+)\/(\d+)\s*[·-]/);
  if (match) return Math.min(Number(match[1]) / Math.max(Number(match[2]), 1), 1) * 100;
  return job.status === 'running' ? 6 : 0;
}

function stageFromProgress(job = {}) {
  if (job.id && job.id !== visualJobId) {
    visualJobId = job.id;
    visualStage = 0;
  }
  visualStage = Math.max(visualStage, Number(job.stage || 0));
  const explicit = String(job.progress || '').match(/^(\d+)\/(\d+)\s*[·-]/);
  if (explicit) visualStage = Math.max(visualStage, Number(explicit[1]));
  if (calculationDone(job)) visualStage = stageCount;
  return Math.min(visualStage, stageCount);
}

// Guardar deja el trabajo en «idle» con el log a la vista: sigue siendo un
// cálculo terminado, no uno parado en su última etapa.
function calculationDone(job = {}) {
  return job.status === 'completed' || Boolean(job.last_saved_id);
}

function renderCalculationMonitor(job = {}) {
  const monitor = document.querySelector('#calculation-monitor');
  const hasCalculation = Boolean(job.id || job.log_path || job.last_log_path);
  monitor.hidden = !hasCalculation;
  if (!hasCalculation) return;
  const stage = stageFromProgress(job);
  document.querySelector('#monitor-title').textContent = job.progress || 'Preparando cálculo Grid';
  document.querySelector('#stage-count').textContent = `${stage} / ${Number(job.stage_total || stageCount)}`;
  document.querySelectorAll('#stage-list [data-stage]').forEach(item => {
    const value = Number(item.dataset.stage);
    item.classList.toggle('completed', value < stage || calculationDone(job));
    item.classList.toggle('current', value === stage && !calculationDone(job));
    item.classList.toggle('failed', value === stage && job.status === 'failed');
  });
}

async function refreshCalculationLog(silent = true) {
  const job = managerState.job || {};
  if (logRequestInFlight || !(job.id || job.log_path || job.last_log_path)) return;
  logRequestInFlight = true;
  try {
    const data = await postManager('log', {lines: 1000});
    const content = (data.lines || []).join('\n') || 'El cálculo todavía no ha escrito mensajes.';
    const live = document.querySelector('#live-log');
    live.textContent = content;
    live.scrollTop = live.scrollHeight;
    const dialog = document.querySelector('#portfolio-log-dialog');
    if (dialog.open) {
      document.querySelector('#portfolio-log-title').textContent = data.path || 'Salida del cálculo Grid';
      const dialogContent = document.querySelector('#portfolio-log-content');
      dialogContent.textContent = content;
      dialogContent.scrollTop = dialogContent.scrollHeight;
    }
  } catch (error) {
    if (!silent) toast(error.message, true);
  } finally {
    logRequestInFlight = false;
  }
}

function renderJob(job = {}, task = {}) {
  const calculating = job.status === 'running';
  const taskActive = ['pending', 'running'].includes(task.status);
  const displayed = taskActive ? task : job;
  const status = displayed.status || 'idle';
  const active = calculating || taskActive;
  const badge = document.querySelector('#builder-status');
  badge.textContent = status.toUpperCase();
  badge.className = `badge ${status}`;
  document.querySelector('#builder-progress').hidden = !active;
  document.querySelector('#builder-progress-text').textContent = displayed.progress || (taskActive ? 'Procesando tarea guardada…' : 'Calculando propuestas Grid…');
  document.querySelector('#builder-progress-bar').style.width = `${taskActive ? 100 : progressPercent(job)}%`;
  document.querySelector('#generate-proposals').disabled = active;
  document.querySelector('#save-settings').disabled = calculating;
  document.querySelector('#reset-settings').disabled = calculating;
  document.querySelector('#portfolio-log').disabled = !(job.log_path || job.last_log_path);
  renderCalculationMonitor(job);
  refreshCalculationLog(true);
  if (active && !pollTimer) pollTimer = setTimeout(() => { pollTimer = null; loadTaskState(); }, 1200);
  if (!active && pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

async function loadTaskState() {
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/task?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const calculationFinished = managerState.job?.status === 'running' && data.job?.status !== 'running';
    const deletionFinished = managerState.task?.operation === 'delete' && ['pending', 'running'].includes(managerState.task?.status) && data.task?.status === 'completed';
    managerState.job = data.job || {};
    managerState.task = data.task || {};
    renderJob(managerState.job, managerState.task);
    if (calculationFinished) {
      await Promise.all([loadManagerState(true), loadPortfolios(selectedId)]);
      if (data.job?.status === 'completed') toast(`${data.job.proposal_count || 0} propuestas Grid listas.`);
      else toast(data.job?.error || 'Falló el cálculo Grid.', true);
      return;
    }
    if (deletionFinished) { selectedId = null; await loadPortfolios(); toast('Portafolio Grid borrado.'); }
  } catch (error) {
    toast(`No se pudo actualizar el proceso: ${error.message}`, true);
    if (!pollTimer) pollTimer = setTimeout(() => { pollTimer = null; loadTaskState(); }, 2500);
  }
}

function renderInventory() {
  const inventory = managerState.inventory || {};
  const rows = inventory.by_symbol || [];
  const quarantine = inventory.quarantine || [];
  document.querySelector('#inventory-summary').textContent = `${number(inventory.available)} disponibles de ${number(inventory.total)} sets Grid · ${number(inventory.symbols)} símbolos`;
  document.querySelector('#inventory-symbols').innerHTML = rows.length ? rows.map(row => `<tr><td><strong>${esc(row.symbol)}</strong></td><td>${number(row.total)}</td><td>${number(row.quarantined)}</td><td>${number(row.used)}</td><td><strong>${number(row.available)}</strong></td></tr>`).join('') : '<tr><td colspan="5">No hay sets Grid para los filtros actuales.</td></tr>';
  document.querySelector('#quarantine-note').textContent = 'No participan en futuras generaciones de Portafolio Grid UBS.';
  renderQuarantineTables(quarantine);
}

function renderProposals() {
  const proposals = managerState.proposals || [];
  const area = document.querySelector('#proposal-area');
  area.hidden = !proposals.length;
  if (!proposals.length) { proposalMembers = []; return; }
  if (!proposals.some(item => item.key === selectedProposal)) selectedProposal = proposals[0].key;
  document.querySelector('#proposal-cards').innerHTML = proposals.map(proposal => {
    const result = proposal.result || {};
    const adjusted = proposal.auto_adjusted_valley ? ` · objetivo ajustado ${number(proposal.requested_valley_dd_pct, 2)}% → ${number(proposal.adjusted_valley_dd_pct, 2)}%` : '';
    const risk = result.daily_dd_summary || {};
    const peak = risk.grid_peak_margin || {};
    return `<button type="button" class="proposal-card ${proposal.key === selectedProposal ? 'selected' : ''} ${peak.exceeds_limit ? 'stress-alert' : ''}" onclick="selectProposal('${esc(proposal.key)}')">
      <span>${esc(proposal.label)}</span><strong>${number(result.total_net_profit, 2)}</strong>
      <small>${number(result.active_strategies)} estrategias · ${number(result.total_lot, 2)} lotes base${adjusted}</small>
      <small>DD riesgo ${number(result.actual_valley_dd, 2)} / ${number(result.target_valley_dd, 2)} · máx(flotante ${number(result.floating_dd_buffer, 2)}, cerrado ${number(result.actual_closed_valley_dd, 2)})</small>
      <small>Escalera abierta ${number(risk.grid_peak_lots, 2)} lotes · margen pico ${number(peak.total, 2)} / ${number(peak.limit, 2)} (${number(peak.usage_pct, 1)}%)${peak.exceeds_limit ? ' · ALERTA' : ''}</small>
      <small>Reserva ${number(proposal.reserve_pct, 1)}% · uso ${number(result.valley_usage_pct, 1)}%</small>
    </button>`;
  }).join('');
  renderSelectedProposal();
}

function selectProposal(key) { selectedProposal = key; renderProposals(); }

// Riesgo propio del grid: lo que no se ve en la curva de operaciones cerradas.
function riskMetrics(risk) {
  const exposure = risk?.grid_open_exposure;
  const margin = risk?.grid_peak_margin;
  if (!exposure && !margin) return '';
  const tiles = [];
  if (exposure?.measured_days) {
    tiles.push(metric(
      number(exposure.binding, 2), 'Flotante vinculante',
      `medido ${number(exposure.measured_open_exposure, 2)} · declarado ${number(exposure.declared_floating_dd, 2)}`,
      Number(exposure.measured_open_exposure) > Number(exposure.declared_floating_dd),
    ));
    tiles.push(metric(
      esc(exposure.worst_day || '—'), 'Peor día de exposición abierta',
      `${number(exposure.coincident_sets)} estrategia(s) a la vez bajo el agua`,
    ));
  }
  if (margin?.total != null) {
    tiles.push(metric(
      number(margin.total, 2), 'Margen de pico',
      `${number(margin.usage_pct, 1)}% de ${number(margin.limit, 2)} · libre ${number(margin.free_margin_pct, 1)}%`,
      Boolean(margin.exceeds_limit),
    ));
  }
  if (risk?.grid_peak_lots != null) {
    tiles.push(metric(number(risk.grid_peak_lots, 2), 'Lotes abiertos a la vez', 'pico simultáneo de la escalera'));
  }
  return tiles.join('');
}

// Escalera abierta del grid: piernas y lotes simultáneos medidos del informe.
// El lote asignado describe la pierna base, no lo que la cuenta llega a tener
// abierto a la vez, que es lo que consume margen.
function ladderCell(member, risk) {
  const entry = (risk?.grid_peak_margin?.by_set || {})[member.set_path || member.set_id || ''];
  if (!entry) return '<td>—</td>';
  const title = `Margen nominal ${number(entry.nominal_margin, 2)} · de pico ${number(entry.peak_margin, 2)} (x${number(entry.peak_exposure_ratio, 1)}) · pierna base ${number(entry.base_leg_lot, 2)}`;
  return `<td title="${esc(title)}"><strong>${number(entry.peak_lots, 2)}</strong> lotes<small>${number(entry.peak_legs)} piernas · x${number(entry.peak_exposure_ratio, 0)}</small></td>`;
}

function memberRow(member, saved = false, index = 0, selectable = false, risk = null) {
  const path = member.set_path || member.set_id || '';
  // Una ya excluida no se vuelve a marcar: excluirla otra vez sólo le
  // reescribiría el motivo que ya tiene.
  const selector = selectable ? `<td><input type="checkbox"${memberIsExcluded(member) ? ' disabled' : ''} aria-label="Seleccionar ${esc(setName(member))}" onchange="toggleDetailSelection(${index},this.checked)"></td>` : '';
  const action = saved
    ? `<td><div class="table-actions"><button type="button" class="secondary table-action" onclick="openReport(${index})">Abrir reporte</button>${memberExclusionButton(member, 'detail', index)}</div></td>`
    : `<td>${memberExclusionButton(member, 'proposal', index)}</td>`;
  return `<tr${excludedRowClass(member)}>${selector}<td title="${esc(path)}"><strong>${esc(setName(member))}</strong><small>${esc(path)}</small>${excludedMemberChip(member)}</td><td>${esc(member.candidate_id || '—')}</td><td><strong>${esc(member.symbol || '')}</strong></td><td>${esc(member.timeframe || '—')}</td><td>${number(member.lot, 2)}</td><td>${number(member.net_profit_contribution, 2)}</td><td>${number(member.standalone_valley_dd, 2)}</td><td title="Fuente: ${esc(member.floating_dd_source || '—')}">${number(member.standalone_floating_dd, 2)}</td><td>${number(member.max_balance_dd_001, 2)}</td><td>${number(member.max_equity_dd_001, 2)}</td><td>${number(member.margin_required, 2)}${member.margin_pct ? ` (${number(member.margin_pct, 1)}%)` : ''}</td>${ladderCell(member, risk)}${action}</tr>`;
}

function renderSelectedProposal() {
  const proposal = (managerState.proposals || []).find(item => item.key === selectedProposal);
  if (!proposal) return;
  proposalMembers = proposal.result?.allocations || [];
  const risk = proposal.result?.daily_dd_summary || null;
  document.querySelector('#proposal-members').innerHTML = proposalMembers.length ? proposalMembers.map((member, index) => memberRow(member, false, index, false, risk)).join('') : '<tr><td colspan="13">Esta variante no contiene sets.</td></tr>';
  document.querySelector('#proposal-risk').innerHTML = riskMetrics(risk);
  // El manager ya calcula el diff para los tres ámbitos; Grid era el único que
  // no lo pintaba, así que una reoptimización no decía qué había cambiado.
  const diff = proposal.diff || [];
  document.querySelector('#proposal-diff-section').hidden = !diff.length;
  document.querySelector('#proposal-diff').innerHTML = diff.map(row => `<tr><td><span class="change-state ${row.state.toLowerCase().replace(' ', '-')}">${esc(row.state)}</span></td><td title="${esc(row.set_path)}">${esc(row.set_name)}</td><td>${esc(row.symbol)}</td><td>${number(row.old_units)}</td><td>${number(row.new_units)}</td><td>${number(row.delta_units)}</td><td>${number(row.old_lot, 2)}</td><td>${number(row.new_lot, 2)}</td></tr>`).join('');
  const warnings = proposal.result?.warnings || [];
  document.querySelector('#proposal-warnings').innerHTML = warnings.length ? `<details><summary>Auditoría y avisos (${warnings.length})</summary><ul>${warnings.map(warning => `<li>${esc(warning)}</li>`).join('')}</ul></details>` : '';
}

async function loadManagerState(focusProposals = false) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager?scope=${scope}`, {cache: 'no-store'});
  const data = await jsonResponse(response);
  if (!response.ok) throw new Error(data.error || response.statusText);
  managerState = data;
  hydrate(data.settings || {});
  renderJob(data.job || {}, data.task || {});
  renderInventory();
  renderProposals();
  if (focusProposals && data.proposals?.length) requestAnimationFrame(() => document.querySelector('#proposal-area').scrollIntoView({behavior: 'smooth', block: 'start'}));
}

function renderSavedList() {
  const rows = portfolioData.portfolios || [];
  document.querySelector('#portfolio-count').textContent = `${rows.length} portafolios`;
  document.querySelector('#portfolio-list').innerHTML = rows.length ? rows.map(row => `<button class="portfolio-list-item ${row.id === selectedId ? 'selected' : ''}" onclick="loadDetail(${row.id})"><span><strong>#${row.id} · ${esc(row.name || 'Grid UBS')}</strong><small>${esc(row.created_at)} · ${esc(row.portfolio_type || 'grid')}</small></span><span><strong>${number(row.total_net_profit, 2)}</strong><small>${row.portfolio_type === 'grid_bundle' ? `3 variantes · ${number(row.active_strategies)} est. seleccionada` : `${number(row.active_strategies)} estrategias`}</small></span></button>`).join('') : '<div class="portfolio-empty">No hay portafolios Grid guardados.</div>';
}

function renderAudit(portfolio) {
  const metrics = portfolio.metrics || {};
  const stress = metrics.stress_bootstrap || {};
  const margin = metrics.margin_summary || {};
  document.querySelector('#detail-audit').innerHTML = [
    metric(number(stress.valley_dd_p50, 2), 'Bootstrap P50', 'sobre equity con flotante'),
    metric(number(stress.valley_dd_p95, 2), 'Bootstrap P95', stress.alert ? 'ALERTA' : '', stress.alert),
    metric(`${number(stress.probability_exceed_effective_pct, 1)}%`, 'P exceder DD efectivo'),
    metric(number(margin.total, 2), 'Margen nominal', `${number(margin.usage_pct, 1)}% de ${number(margin.limit, 2)}`),
    riskMetrics(metrics.daily_dd_summary),
  ].join('');
  const decisions = portfolio.decisions || [];
  document.querySelector('#detail-decisions').innerHTML = decisions.length ? decisions.map(row => `<tr><td>${number(row.step)}</td><td>${esc(row.action)}</td><td>${esc(setName({set_id: row.set_id || row.to_set_id}))}</td><td>${number(row.gain, 2)}</td><td>${number(row.valley_cost, 2)}</td><td>${number(row.score, 3)}</td><td>${esc(row.reason || '')}</td></tr>`).join('') : '<tr><td colspan="7">No hay decisiones guardadas.</td></tr>';
}

function renderSavedVariant(key) {
  const portfolio = detailPortfolio || {};
  const metrics = portfolio.metrics || {};
  const variants = metrics.variants || {};
  const order = (metrics.variant_order || []).filter(variantKey => variants[variantKey]);
  const selector = document.querySelector('#detail-variants');
  if (!order.length) {
    selector.hidden = true;
    selectedDetailVariant = null;
  } else {
    if (!order.includes(key)) key = order.includes(metrics.selected_variant) ? metrics.selected_variant : order[0];
    selectedDetailVariant = key;
    selector.hidden = false;
    selector.innerHTML = order.map(variantKey => {
      const variant = variants[variantKey] || {};
      const summary = variant.summary || {};
      return `<button type="button" class="proposal-card ${variantKey === key ? 'selected' : ''}" onclick="selectSavedVariant('${esc(variantKey)}')">
        <span>${esc(variant.label || variantKey)}</span><strong>${number(summary.total_net_profit, 2)}</strong>
        <small>${number(summary.active_strategies)} estrategias · ${number(summary.total_lot, 2)} lotes</small>
        <small>DD riesgo ${number(summary.actual_valley_dd, 2)} / ${number(summary.target_valley_dd, 2)} · máx(flotante ${number(summary.floating_dd_buffer, 2)}, cerrado ${number(summary.actual_closed_valley_dd, 2)})</small>
      </button>`;
    }).join('');
  }
  const variant = selectedDetailVariant ? variants[selectedDetailVariant] || {} : {};
  const summary = variant.summary || portfolio;
  document.querySelector('#detail-metrics').innerHTML = [
    metric(number(portfolio.capital, 2), 'Capital'), metric(number(summary.total_net_profit, 2), 'Net histórico total'),
    metric(number(summary.actual_valley_dd, 2), 'DD riesgo máx.', `máx(flotante ${number(summary.floating_dd_buffer, 2)}, cerrado ${number(summary.actual_closed_valley_dd, 2)}) · límite ${number(summary.target_valley_dd, 2)}`),
    metric(number(summary.total_lot, 2), 'Lote total'), metric(number(summary.active_strategies), 'Estrategias'),
  ].join('');
  document.querySelector('#detail-note').textContent = [friendlyReason(summary.stop_reason), summary.binding_constraint].filter(Boolean).join(' · ');
  const allMembers = portfolio.members || [];
  detailMembers = selectedDetailVariant
    ? allMembers.filter(member => member.variant_key === selectedDetailVariant)
    : allMembers;
  // Cambiar de variante repinta otra tabla: los índices seleccionados dejarían
  // de apuntar a las mismas estrategias, así que la selección se descarta.
  selectedDetailMembers.clear();
  const bundle = isBundlePortfolio(portfolio);
  document.querySelector('#detail-select-column').hidden = !bundle;
  document.querySelector('#detail-exclude-selected').hidden = !bundle;
  document.querySelector('#detail-select-all').checked = false;
  const risk = variant.daily_dd_summary || null;
  document.querySelector('#portfolio-members').innerHTML = detailMembers.length
    ? detailMembers.map((member, index) => memberRow(member, true, index, bundle, risk)).join('')
    : `<tr><td colspan="${bundle ? 14 : 13}">Esta variante no tiene sets guardados.</td></tr>`;
  updateDetailSelection();
  const label = String(variant.label || '');
  const decisions = (portfolio.decisions || []).filter(row => !selectedDetailVariant || !label || String(row.reason || '').startsWith(`${label}:`));
  renderAudit({metrics: variant, decisions});
}

function selectSavedVariant(key) { renderSavedVariant(key); }

// El paquete Grid guardado es siempre A/M/C: excluir un set invalida las tres
// variantes, así que se pone en cuarentena y se borra el paquete entero, igual
// que en el Portafolio UBS.
function isBundlePortfolio(portfolio) {
  return String(portfolio?.portfolio_type || '').toLowerCase() === 'grid_bundle'
    || Boolean(portfolio?.metrics?.portfolio_bundle);
}

function updateDetailSelection() {
  const button = document.querySelector('#detail-exclude-selected');
  const selectAll = document.querySelector('#detail-select-all');
  const count = selectedDetailMembers.size;
  button.textContent = `Excluir seleccionadas (${count})`;
  button.disabled = count === 0;
  selectAll.checked = detailMembers.length > 0 && count === detailMembers.length;
  selectAll.indeterminate = count > 0 && count < detailMembers.length;
}

function toggleDetailSelection(index, checked) {
  if (checked) selectedDetailMembers.add(index); else selectedDetailMembers.delete(index);
  updateDetailSelection();
}

async function excludeStrategy(source, index) {
  const member = source === 'proposal' ? proposalMembers[index] : detailMembers[index];
  if (!member) return;
  const name = setName(member);
  const saved = source === 'detail';
  const message = saved
    ? `${name} se pondrá en cuarentena. El paquete Grid A/M/C #${selectedId} no se modifica: sigue guardado con esta estrategia.`
    : `${name} dejará de participar en futuras generaciones Grid.`;
  const plan = await planExclusion({
    setPath: member.set_path || member.set_id, setName: name, title: `Excluir ${name}`, detail: message,
    portfolioId: saved ? selectedId : null,
  });
  if (!plan) return;
  const verdict = plan.reasonCode === 'manual' ? '' : ` · ${exclusionReasonLabel(plan.reasonCode)}`;
  const affectedPortfolioId = selectedId;
  try {
    await withOverlay(
      'Excluyendo estrategia Grid',
      `Poniendo ${name} en cuarentena…`,
      async () => {
        await runExclusion(plan, {set_path: member.set_path || member.set_id, portfolio_id: saved ? affectedPortfolioId : null, reason_code: plan.reasonCode});
        selectedProposal = null;
        if (saved) selectedId = null;
        await Promise.all([loadManagerState(), loadPortfolios()]);
      },
    );
    toast((saved ? `${name} puesta en cuarentena y paquete Grid #${affectedPortfolioId} borrado.` : `${name} puesta en cuarentena.`) + verdict + exclusionCountNote(plan));
  } catch (error) { toast(error.message, true); }
}

async function excludeSelectedStrategies() {
  if (!selectedId || !selectedDetailMembers.size) return;
  const members = [...selectedDetailMembers].sort((a, b) => a - b).map(index => detailMembers[index]).filter(Boolean);
  if (!members.length) return;
  const count = members.length;
  const reasonCode = await askExclusionReason({
    title: `Excluir ${count} estrategia${count === 1 ? '' : 's'}`,
    detail: `Se pondrán ${count} estrategia${count === 1 ? '' : 's'} en cuarentena. El paquete Grid A/M/C #${selectedId} no se modifica: sigue guardado con ellas.`,
  });
  if (!reasonCode) return;
  const affectedPortfolioId = selectedId;
  try {
    await withOverlay(
      'Excluyendo estrategias Grid',
      `Poniendo ${count} estrategia${count === 1 ? '' : 's'} en cuarentena…`,
      async () => {
        await postManager('exclude', {portfolio_id: affectedPortfolioId, set_paths: members.map(member => member.set_path || member.set_id), reason_code: reasonCode});
        selectedProposal = null;
        selectedDetailMembers.clear();
        await Promise.all([loadManagerState(), loadPortfolios()]);
      },
    );
    toast(`${count} estrategia${count === 1 ? '' : 's'} puesta${count === 1 ? '' : 's'} en cuarentena.`);
  } catch (error) { toast(error.message, true); }
}

async function reinstateStrategy(source, index) {
  const member = source === 'proposal' ? proposalMembers[index] : detailMembers[index];
  if (!member) return;
  const affectedPortfolioId = selectedId;
  try {
    if (await reinstateMember(member)) {
      await Promise.all([loadManagerState(), loadPortfolios(affectedPortfolioId)]);
    }
  } catch (error) { toast(error.message, true); }
}

async function requalifyStrategy(quarantineId, currentCode) {
  const target = await askQuarantineTarget({
    title: 'Cambiar estado de la estrategia',
    detail: 'Reclasificar deshace el veredicto vigente antes de aplicar el nuevo, así que nunca se acumulan.',
    current: currentCode,
  });
  if (!target) return;
  if (quarantineTargetIsTheSame(target, currentCode)) {
    toast(`La estrategia ya está en «${exclusionReasonLabel(target)}».`);
    return;
  }
  try {
    await postManager('requalify', {quarantine_id: quarantineId, reason_code: target});
    toast(target === 'pool' ? 'Estrategia reintegrada al pool.' : `Estrategia movida a «${exclusionReasonLabel(target)}».`);
    await loadManagerState();
  } catch (error) { toast(error.message, true); }
}

async function loadDetail(id) {
  selectedId = Number(id);
  renderSavedList();
  document.querySelector('#portfolio-empty').hidden = true;
  document.querySelector('#portfolio-detail').hidden = false;
  document.querySelector('#portfolio-members').innerHTML = '<tr><td colspan="14">Cargando detalle…</td></tr>';
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios/${selectedId}?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const portfolio = data.portfolio || {};
    document.querySelector('#detail-title').textContent = portfolio.name || `Portafolio Grid #${portfolio.id}`;
    document.querySelector('#detail-meta').textContent = `#${portfolio.id} · ${portfolio.created_at || ''}`;
    document.querySelector('#detail-type').textContent = portfolio.portfolio_type || 'GRID';
    document.querySelector('#detail-undo').disabled = !(portfolio.versions || []).length;
    detailPortfolio = portfolio;
    renderSavedVariant(portfolio.metrics?.selected_variant || null);
  } catch (error) { toast(error.message, true); }
}

async function loadPortfolios(preferredId = null) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios?scope=${scope}`, {cache: 'no-store'});
  const data = await jsonResponse(response);
  if (!response.ok) throw new Error(data.error || response.statusText);
  portfolioData = data;
  document.querySelector('#portfolio-title').textContent = data.node?.name || nodeId;
  document.querySelector('#portfolio-subtitle').textContent = `${data.node?.broker || ''} · ${data.node?.account_type || ''} · Grid UBS`;
  const summary = data.summary || {};
  document.querySelector('#portfolio-summary').innerHTML = [[summary.total || 0, 'Portafolios Grid'], [summary.strategies || 0, 'Estrategias guardadas'], [summary.latest_id ? `#${summary.latest_id}` : '—', 'Último portafolio'], ['GRID', 'Ámbito']].map(([value, label]) => `<div class="metric"><strong>${esc(value)}</strong><span>${esc(label)}</span></div>`).join('');
  const rows = data.portfolios || [];
  selectedId = preferredId && rows.some(row => row.id === preferredId) ? preferredId : selectedId && rows.some(row => row.id === selectedId) ? selectedId : rows[0]?.id || null;
  renderSavedList();
  if (selectedId) await loadDetail(selectedId);
  else { document.querySelector('#portfolio-detail').hidden = true; document.querySelector('#portfolio-empty').hidden = false; }
}

async function downloadPortfolioExport(portfolioId) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/export-download`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({scope, portfolio_id: portfolioId})});
  if (!response.ok) { const data = await jsonResponse(response); throw new Error(data.error || response.statusText); }
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = match?.[1] || `PORTAFOLIO_GRID_${portfolioId}.zip`;
  document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(link.href);
  return {exported: Number(response.headers.get('X-Exported-Sets') || 0), missing: Number(response.headers.get('X-Missing-Sets') || 0)};
}

async function saveSettings(notify = true) {
  const data = await postManager('settings', formPayload());
  // Los filtros del formulario deciden qué cuenta el inventario: el guardado lo
  // devuelve recalculado para que la tabla siga a las casillas al marcarlas.
  if (data.inventory) { managerState.inventory = data.inventory; renderInventory(); }
  if (notify) toast('Configuración Grid guardada.');
}

form.addEventListener('change', () => {
  clearTimeout(settingsSaveTimer);
  settingsSaveTimer = setTimeout(() => { if (form.checkValidity()) saveSettings(false).catch(error => toast(error.message, true)); }, 500);
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  try { await postManager('generate', formPayload()); selectedProposal = null; await loadManagerState(); toast('Cálculo Grid iniciado; el progreso queda visible aquí.'); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#save-settings').addEventListener('click', async () => {
  if (!form.reportValidity()) return;
  try { await withOverlay('Guardando configuración Grid', 'Persistiendo los filtros y límites de esta tarjeta…', () => saveSettings()); await loadManagerState(); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#reset-settings').addEventListener('click', () => {
  hydrate({
    capital: 10000, valley_dd_pct: 10, dd_reserve_pct: 10, top_k_per_symbol: 3,
    max_total_candidates: 30, max_sets_per_symbol: 1, min_trades_2020_2026: 100,
    max_margin_pct: 100, account_leverage: 1000, max_open_overlap: 0.6,
    exclude_used_sets: true, use_correlation: true,
    require_3_positive_months_6m: false, validate_margin: true,
  });
  toast('Valores restablecidos; pulsa Guardar configuración para persistirlos.');
});

async function saveSelectedProposal(exportAfter = false) {
  if (!selectedProposal) return;
  try {
    const data = await withOverlay('Guardando paquete Grid A/M/C', 'Persistiendo las tres variantes con sus composiciones independientes…', () => postManager('save', {proposal_key: selectedProposal}));
    const savedCount = Object.keys(data.portfolio_ids || {}).length || 1;
    selectedProposal = null;
    await Promise.all([loadManagerState(), loadPortfolios(data.portfolio_id)]);
    if (exportAfter) {
      const exported = await withOverlay('Preparando exportación Grid', 'Comprimiendo los sets y el resumen del portafolio…', () => downloadPortfolioExport(data.portfolio_id));
      toast(`${savedCount} variantes Grid guardadas; ZIP del paquete con ${exported.exported} set(s)${exported.missing ? `; ${exported.missing} omitidos` : ''}.`);
    } else toast(`${savedCount} variantes Grid guardadas.`);
  } catch (error) { toast(error.message, true); }
}

document.querySelector('#save-proposal').addEventListener('click', () => saveSelectedProposal());
document.querySelector('#save-export-proposal').addEventListener('click', () => saveSelectedProposal(true));

document.querySelector('#portfolio-log').addEventListener('click', async () => {
  try { const data = await postManager('log', {lines: 1000}); document.querySelector('#portfolio-log-title').textContent = data.path || 'Salida del cálculo Grid'; document.querySelector('#portfolio-log-content').textContent = (data.lines || []).join('\n'); document.querySelector('#portfolio-log-dialog').showModal(); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#detail-reoptimize').addEventListener('click', async () => {
  if (!selectedId || !confirm(`Se calcularán nuevas propuestas para el portafolio Grid #${selectedId}. El guardado no cambia hasta que elijas una. ¿Continuar?`)) return;
  try { await postManager('reoptimize', {...formPayload(), portfolio_id: selectedId}); selectedProposal = null; await loadManagerState(); toast('Reoptimización Grid iniciada.'); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#detail-exclude-selected').addEventListener('click', excludeSelectedStrategies);
document.querySelector('#detail-select-all').addEventListener('change', event => {
  selectedDetailMembers = event.target.checked ? new Set(detailMembers.map((_, index) => index)) : new Set();
  document.querySelectorAll('#portfolio-members input[type="checkbox"]').forEach(input => { input.checked = event.target.checked; });
  updateDetailSelection();
});

document.querySelector('#detail-undo').addEventListener('click', async () => {
  if (!selectedId || !confirm(`¿Restaurar la versión anterior del portafolio Grid #${selectedId}?`)) return;
  try { const data = await withOverlay('Restaurando portafolio Grid', 'Recuperando la última versión guardada…', () => postManager('undo', {portfolio_id: selectedId})); await loadPortfolios(selectedId); toast(`Versión ${data.restored_version} restaurada.`); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#detail-export').addEventListener('click', async () => {
  if (!selectedId) return;
  const button = document.querySelector('#detail-export');
  button.disabled = true;
  try {
    if (managerState.capabilities?.export_mode === 'download') {
      const data = await withOverlay('Preparando exportación Grid', 'Comprimiendo los sets y el resumen del portafolio…', () => downloadPortfolioExport(selectedId));
      toast(`ZIP descargado con ${data.exported} set(s)${data.missing ? `; ${data.missing} omitidos` : ''}.`);
    } else {
      const selection = await postManager('choose-export-folder');
      if (!selection.cancelled && selection.folder) { const data = await postManager('export', {portfolio_id: selectedId, destination: selection.folder}); toast(`Exportados ${data.exported} set(s) a ${data.folder}.`); }
    }
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});

document.querySelector('#detail-delete').addEventListener('click', async () => {
  if (!selectedId || !confirm(`¿Borrar el portafolio Grid #${selectedId}? Sus sets volverán a estar disponibles.`)) return;
  try { const data = await withOverlay('Enviando borrado', `Añadiendo el portafolio Grid #${selectedId} a tareas pendientes…`, () => postManager('delete', {portfolio_id: selectedId})); managerState.task = data.task || {}; renderJob(managerState.job || {}, managerState.task); toast('Borrado añadido a tareas pendientes.'); }
  catch (error) { toast(error.message, true); }
});

async function openReport(index) {
  const member = detailMembers[index];
  if (!member || !selectedId) return;
  try { const data = await postManager('open-report', {portfolio_id: selectedId, set_path: member.set_path}); toast(`Reporte abierto: ${data.report}`); }
  catch (error) { toast(error.message, true); }
}

document.querySelector('#portfolio-import').addEventListener('click', async () => {
  const button = document.querySelector('#portfolio-import');
  button.disabled = true;
  try {
    // El selector va antes del velo: taparlo mientras se busca la carpeta seria
    // un estorbo. La pantalla de carga cubre solo la reconstruccion, que relee
    // los informes de cada estrategia y puede tardar.
    const origin = await pickPortfolioImportSource('grid', managerState.capabilities?.export_mode, postManager);
    if (!origin) return;
    const {label, ...request} = origin;
    const progress = portfolioImportProgress(label);
    let data = null;
    await withOverlay(progress.title, progress.detail, async () => {
      data = await postManager('import', {scope: 'grid', ...request});
      await Promise.all([loadManagerState(), loadPortfolios()]);
    });
    toast(describePortfolioImport(data));
  }
  catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});

document.querySelector('#portfolio-refresh').addEventListener('click', () => Promise.all([loadManagerState(), loadPortfolios(selectedId)]).catch(error => toast(error.message, true)));

if (!nodeId) document.body.innerHTML = '<p>Falta seleccionar el nodo.</p>';
else Promise.all([loadManagerState(true), loadPortfolios()]).catch(error => toast(error.message, true));
