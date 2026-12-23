const queryParams = new URLSearchParams(location.search);
const nodeId = queryParams.get('node') || '';
const scope = 'full_history';
const monthNames = ['', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];
const groups = ['Forex', 'Metals', 'Indices', 'Energies', 'Crypto', 'Stocks', 'Bonds', 'Softs'];
const form = document.querySelector('#portfolio-form');
const listEl = document.querySelector('#portfolio-list');
const detailEl = document.querySelector('#portfolio-detail');
const emptyEl = document.querySelector('#portfolio-empty');
let portfolioData = {portfolios: [], summary: {}};
let selectedId = null;
let currentDetail = null;
let managerState = {proposals: []};
let selectedProposal = null;
let pollTimer = null;
let proposalMembers = [];
let detailMembers = [];
let selectedDetailVariant = null;
let selectedDetailMembers = new Set();
let settingsSaveTimer = null;
let settingsSaveQueue = Promise.resolve();
let taskStateObserved = false;
let lastTaskMarker = '';
let logRequestInFlight = false;
let visualStage = 0;
let visualJobId = '';
let managedSymbol = '';
let managedSymbolSets = [];
const stageCount = document.querySelectorAll('#stage-list [data-stage]').length;

const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'}[c]));
const number = (value, digits = 0) => value == null || Number.isNaN(Number(value)) ? '—' : Number(value).toLocaleString('es-ES', {minimumFractionDigits: digits, maximumFractionDigits: digits});
const recentContribution = member => Math.max(Number(member.recent_net_profit_001 || 0), 0) * Number(member.units || 0);
const recentContributionText = (member, total) => `${number(recentContribution(member), 2)} (${number(total > 0 ? recentContribution(member) / total * 100 : 0, 1)}%)`;
const metric = (value, label, note = '', alert = false) => `<div class="detail-metric ${alert ? 'metric-alert' : ''}"><strong>${esc(value)}</strong><span>${esc(label)}</span>${note ? `<small>${esc(note)}</small>` : ''}</div>`;
const friendlyReason = value => String(value || '')
  // El texto viejo sigue traducido: los portafolios ya guardados lo llevan dentro.
  .replace(/seleccionado ([^;]+)/i, 'base de composición $1')
  .replace('No valid +0.01 increment found without breaking DD constraints', 'No existe otro incremento de 0,01 que respete el DD')
  .replace('No valid +0.01 increment left in the candidate pool', 'No queda ningún incremento de 0,01 en el pool')
  .replace('No valid +0.01 increment:', 'No existe otro incremento de 0,01. Bloqueado por:')
  .replace('DD limits', 'límite de DD')
  .replace('correlation limits', 'correlación entre pares')
  .replace('portfolio correlation', 'correlación con otros portafolios')
  .replace('unit/group/margin caps', 'topes de unidades/grupo/margen');
// Dos mejoras del mismo portafolio y modo sólo se distinguen por el criterio
// con que se eligieron. El servidor manda la etiqueta ya resuelta; aquí no se
// reimplementa el diccionario para que no puedan divergir.
const improvementPriorityText = row => {
  const origin = row?.improvement_origin || {};
  if (!origin.priority_label && origin.added_count == null && Number(origin.depth) <= 1) return '';
  const priority = origin.priority_label ? ` · prioridad ${esc(origin.priority_label)}` : '';
  const added = origin.added_count == null ? '' : ` · +${number(origin.added_count)}`;
  const ancestry = Number(origin.depth) > 1 ? ` · raíz #${number(origin.root_id)} · nivel ${number(origin.depth)}` : '';
  return `${priority}${added}${ancestry}`;
};
const improvementStressText = comparison => comparison?.status === 'completed'
  ? `Estrés vs base: P95 ${number(comparison.baseline?.valley_dd_p95, 2)} → ${number(comparison.improved?.valley_dd_p95, 2)} (${Number(comparison.valley_dd_p95_delta) >= 0 ? '+' : ''}${number(comparison.valley_dd_p95_delta, 2)}); P>DD efectivo ${Number(comparison.probability_exceed_effective_delta_pp) >= 0 ? '+' : ''}${number(comparison.probability_exceed_effective_delta_pp, 1)} pp`
  : '';

async function jsonResponse(response) {
  const text = await response.text();
  try { return text ? JSON.parse(text) : {}; } catch { return {error: text || response.statusText}; }
}

function toast(message, error = false) {
  const el = document.querySelector('#toast');
  el.textContent = message;
  el.className = error ? 'show error' : 'show';
  setTimeout(() => el.className = '', 5500);
}

function scopeLabel() { return 'UBS Portafolio'; }

function setupScope() {
  document.querySelector('#portfolio-eyebrow').textContent = scopeLabel().toUpperCase();
  document.querySelector('#builder-title').textContent = 'Configuración A/M/C central';
  document.querySelector('#asset-groups').innerHTML = groups.map(group => `<label><input type="checkbox" name="group_${group}" value="${group}"> ${group}</label>`).join('');
}

function setField(name, value) {
  const field = form.elements[name];
  if (!field) return;
  if (field.type === 'checkbox') field.checked = Boolean(value); else field.value = value == null ? '' : value;
}

function hydrate(settings) {
  Object.entries(settings || {}).forEach(([key, value]) => { if (key !== 'allowed_asset_groups') setField(key, value); });
  const allowed = new Set(settings.allowed_asset_groups || groups);
  groups.forEach(group => setField(`group_${group}`, allowed.has(group)));
  syncActivePortfolioFilter();
}

function syncActivePortfolioFilter() {
  const activeOnly = form.elements.active_portfolios_only;
  const excludeUsed = form.elements.exclude_used_sets;
  const minTrades = form.elements.min_trades_2020_2026;
  if (activeOnly.checked) excludeUsed.checked = false;
  excludeUsed.disabled = activeOnly.checked;
  // El minimo de operaciones es un criterio del embudo y el pool ya es lo que
  // se opera en real; el backend lo fuerza a 0 igualmente.
  if (activeOnly.checked) minTrades.value = 0;
  minTrades.disabled = activeOnly.checked;
}

const numericFields = ['capital', 'valley_dd_pct', 'top_k_per_symbol', 'max_total_candidates', 'min_trades_2020_2026', 'min_strategy_recent_contribution_pct', 'max_units_per_set', 'max_total_units', 'max_units_per_symbol', 'max_sets_per_symbol', 'dd_reserve_pct', 'search_restarts', 'account_leverage', 'max_margin_pct', 'max_pair_corr', 'max_downside_corr', 'max_dd_overlap', 'max_portfolio_corr'];
const booleanFields = ['run_local_search', 'deep_optimization', 'experimental_full_search', 'use_correlation', 'require_3_positive_months_6m', 'grid_off', 'active_portfolios_only', 'exclude_used_sets', 'exclude_excluded_families', 'include_accepted_seeds', 'engine_v3'];

function formPayload(includeAutomaticCheck = false) {
  const payload = {scope, portfolio_type: form.elements.portfolio_type.value, margin_profile: form.elements.margin_profile.value, allowed_asset_groups: groups.filter(group => form.elements[`group_${group}`].checked)};
  numericFields.forEach(key => {
    const field = form.elements[key];
    if (!field || field.closest('[hidden]')) return;
    payload[key] = field.value === '' ? null : Number(field.value);
  });
  booleanFields.forEach(key => { const field = form.elements[key]; if (field) payload[key] = field.checked; });
  payload.disabled_symbols = [...(managerState.settings?.disabled_symbols || [])];
  if (includeAutomaticCheck) {
    payload.automatic_save = document.querySelector('#generation-auto-save').checked;
    payload.automatic_save_key = document.querySelector('#generation-auto-save-key').value;
    payload.automatic_manual_check = window.manualCheckAutomation?.payload('generation') ?? null;
  }
  return payload;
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
  // Completar un portafolio tiene 3 etapas y no 5: el contador sigue al trabajo,
  // no a la lista de nombres, que describe el camino normal.
  const total = Number(job.stage_total || stageCount);
  document.querySelector('#monitor-title').textContent = job.progress || 'Preparando cálculo UBS';
  document.querySelector('#stage-count').textContent = `${stage} / ${total}`;
  document.querySelectorAll('#stage-list [data-stage]').forEach(item => {
    const value = Number(item.dataset.stage);
    item.hidden = value > total;
    item.classList.toggle('completed', value < stage || calculationDone(job));
    item.classList.toggle('current', value === stage && !calculationDone(job));
    item.classList.toggle('failed', value === stage && job.status === 'failed');
  });
  const progressBar = document.querySelector('#builder-progress .progress-track span');
  if (progressBar) progressBar.style.width = `${Math.max(stage, 0) / Math.max(total, 1) * 100}%`;
}

async function refreshCalculationLog(silent = true) {
  const job = managerState.job || {};
  if (logRequestInFlight || !(job.id || job.log_path || job.last_log_path)) return;
  logRequestInFlight = true;
  try {
    const data = await postManager('log', {scope, lines: 1000});
    const content = (data.lines || []).join('\n') || 'El cálculo todavía no ha escrito mensajes.';
    const live = document.querySelector('#live-log');
    live.textContent = content;
    live.scrollTop = live.scrollHeight;
    const dialog = document.querySelector('#portfolio-log-dialog');
    if (dialog.open) {
      document.querySelector('#portfolio-log-title').textContent = data.path || 'Salida del cálculo';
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

function jobBadge(job, task = {}) {
  const calculationRunning = ['running', 'stopping'].includes(job?.status);
  const taskActive = ['pending', 'running'].includes(task?.status);
  const displayed = taskActive || (!calculationRunning && task?.status && task.status !== 'idle') ? task : job;
  const status = displayed?.status || 'idle';
  const operation = job?.operation || 'generate';
  const el = document.querySelector('#builder-status');
  el.textContent = status.toUpperCase();
  el.className = `badge ${status}`;
  const active = calculationRunning || taskActive;
  document.querySelector('#builder-progress').hidden = !active;
  document.querySelector('#builder-progress-text').textContent = displayed?.progress || 'Calculando…';
  document.querySelector('#generate-proposals').disabled = active;
  const stopButton = document.querySelector('#stop-calculation');
  stopButton.disabled = job?.status !== 'running';
  stopButton.textContent = job?.status === 'stopping' ? 'Deteniendo…' : 'Detener';
  document.querySelector('#save-settings').disabled = calculationRunning;
  document.querySelector('#reset-settings').disabled = calculationRunning;
  document.querySelector('#detail-improve').disabled = active;
  document.querySelector('#detail-repair').disabled = active;
  document.querySelector('#portfolio-log').disabled = !(job?.log_path || job?.last_log_path);
  const opText = taskActive && task.operation === 'delete' ? `Borrado del portafolio #${task.portfolio_id}` : operation === 'repair' ? `Arreglo del portafolio #${job.portfolio_id}` : operation === 'improve' ? `Mejora de la base #${job.portfolio_id}` : '';
  document.querySelector('#proposal-operation').textContent = opText;
  document.querySelector('#save-proposal').textContent = operation === 'repair' ? 'Guardar arreglo como otro portafolio' : operation === 'improve' ? 'Guardar mejora como otro portafolio' : 'Guardar seleccionada';
  renderCalculationMonitor(job || {});
  refreshCalculationLog(true);
  if (active && !pollTimer) pollTimer = setTimeout(() => { pollTimer = null; loadTaskState(); }, 1800);
  if (!active && pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

async function loadTaskState() {
  if (!nodeId) return;
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/task?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const calculationFinished = managerState.job?.status === 'running' && data.job?.status !== 'running';
    managerState.job = data.job || {};
    managerState.task = data.task || {};
    if (calculationFinished) {
      await loadManagerState(data.job?.status === 'completed');
      const automatic = data.job?.automatic_save_result || {};
      if (automatic.status === 'saved') {
        await loadPortfolios(automatic.portfolio_id);
        const manual = automatic.manual_check?.status;
        const suffix = manual === 'queued' ? ' Comprobación manual encolada.'
          : manual === 'started' ? ' Comprobación manual iniciada.'
            : manual === 'skipped' ? ' No había estrategias nuevas que comprobar.'
              : manual === 'failed' ? ` Falló la comprobación manual: ${automatic.manual_check.error}` : '';
        toast(`Portafolio #${automatic.portfolio_id} guardado automáticamente.${suffix}`, manual === 'failed');
      } else if (automatic.status === 'failed') {
        toast(`Falló el guardado automático: ${automatic.error}. La propuesta sigue disponible.`, true);
      }
      return;
    }
    jobBadge(managerState.job, managerState.task);
    handleTaskTransition(managerState.task);
    if (managerState.job?.status === 'failed') toast(managerState.job.error || 'Falló el cálculo', true);
  } catch (error) {
    if (!pollTimer) pollTimer = setTimeout(() => { pollTimer = null; loadTaskState(); }, 2500);
    toast(`No se pudo actualizar la tarea: ${error.message}`, true);
  }
}

function handleTaskTransition(task = {}) {
  if (!task.id) return;
  const marker = `${task.id}:${task.status}`;
  if (!taskStateObserved) {
    taskStateObserved = true;
    lastTaskMarker = marker;
    return;
  }
  if (marker === lastTaskMarker) return;
  lastTaskMarker = marker;
  if (task.status === 'completed' && task.operation === 'delete') {
    const portfolioId = Number(task.portfolio_id);
    if (selectedId === portfolioId) selectedId = null;
    loadPortfolios(selectedId).catch(error => toast(`El portafolio se borró, pero no se pudo actualizar la lista: ${error.message}`, true));
    toast(`Portafolio #${portfolioId} borrado.`);
  } else if (task.status === 'failed') {
    toast(task.error || 'Falló la tarea pendiente.', true);
  }
}

function renderInventory() {
  const inventory = managerState.inventory || {};
  const rows = inventory.by_symbol || [];
  const quarantine = inventory.quarantine || [];
  document.querySelector('#inventory-summary').textContent = `${number(inventory.available)} disponibles de ${number(inventory.total)} sets · ${number(inventory.symbols)} símbolos`;
  document.querySelector('#inventory-symbols').innerHTML = rows.length ? rows.map(row => {
    const state = row.disabled ? 'Deshabilitado' : 'Habilitado';
    return `<tr><td><button type="button" class="symbol-manage-link" data-manage-symbol="${esc(row.symbol)}"><strong>${esc(row.symbol)}</strong></button></td><td>${number(row.total)}</td><td>${number(row.quarantined)}</td><td>${number(row.used)}</td><td><strong>${number(row.available)}</strong></td><td><button type="button" class="secondary table-action" data-manage-symbol="${esc(row.symbol)}">${state}</button></td></tr>`;
  }).join('') : '<tr><td colspan="6">No hay sets para los filtros actuales.</td></tr>';
  document.querySelector('#quarantine-title').textContent = 'Estrategias excluidas';
  document.querySelector('#quarantine-note').textContent = 'No participan en futuras generaciones de Portafolio UBS.';
  renderQuarantineTables(quarantine);
}

const symbolDialog = document.querySelector('#symbol-manager-dialog');

function setDisabledSymbol(listName, symbol, disabled) {
  if (!managerState.settings) managerState.settings = {};
  const values = new Map((managerState.settings?.[listName] || []).map(value => [String(value).toLowerCase(), String(value)]));
  if (disabled) values.set(symbol.toLowerCase(), symbol); else values.delete(symbol.toLowerCase());
  managerState.settings[listName] = [...values.values()];
}

function updateSymbolSelectionCount() {
  const fields = [...document.querySelectorAll('[data-symbol-set]')];
  const selected = fields.filter(field => field.checked).length;
  document.querySelector('#symbol-selected-count').textContent = `${selected} de ${fields.length} seleccionados`;
  document.querySelector('#symbol-select-all').checked = fields.length > 0 && selected === fields.length;
  document.querySelector('#symbol-select-all').indeterminate = selected > 0 && selected < fields.length;
  document.querySelector('#symbol-export-selected').disabled = selected === 0;
}

function renderManagedSymbolSets() {
  document.querySelector('#symbol-set-rows').innerHTML = managedSymbolSets.length ? managedSymbolSets.map((row, index) => `<tr><td><input type="checkbox" data-symbol-set data-index="${index}" ${row.exists ? 'checked' : 'disabled'} aria-label="Exportar ${esc(row.set_name)}"></td><td><strong class="symbol-set-name" title="${esc(row.set_name)}">${esc(shortSetName(row.set_name))}</strong>${row.family ? `<small>${esc(row.family)}</small>` : ''}${row.exists ? '' : '<small class="error-text">No está en disco</small>'}</td><td>${esc(row.account || '—')}</td><td>${esc(row.timeframe || '—')}</td><td><span class="symbol-set-state ${esc(row.state)}">${esc(row.state_label)}</span></td><td><button type="button" class="secondary table-action" data-symbol-change-state="${index}">Cambiar estado</button></td></tr>`).join('') : '<tr><td colspan="6">No se encontraron sets.</td></tr>';
  updateSymbolSelectionCount();
}

async function loadManagedSymbolSets(symbol) {
  const data = await postManager('symbol-sets', {scope, symbol});
  managedSymbol = data.symbol;
  managedSymbolSets = data.sets || [];
  document.querySelector('#symbol-manager-title').textContent = `Familia ${data.symbol}`;
  const excluded = managedSymbolSets.filter(item => item.state === 'excluded').length;
  document.querySelector('#symbol-manager-summary').textContent = `${number(data.total)} sets de la familia · ${number(excluded)} excluidos`;
  renderManagedSymbolSets();
}

async function openSymbolManager(symbol) {
  managedSymbol = symbol;
  managedSymbolSets = [];
  const row = (managerState.inventory?.by_symbol || []).find(item => String(item.symbol).toLowerCase() === symbol.toLowerCase()) || {};
  document.querySelector('#symbol-manager-title').textContent = `Familia ${symbol}`;
  document.querySelector('#symbol-manager-summary').textContent = 'Cargando los sets de la familia, incluidos los excluidos…';
  document.querySelector('#symbol-disabled').checked = Boolean(row.disabled);
  document.querySelector('#symbol-set-rows').innerHTML = '<tr><td colspan="6">Cargando…</td></tr>';
  symbolDialog.showModal();
  try {
    await loadManagedSymbolSets(symbol);
  } catch (error) {
    document.querySelector('#symbol-set-rows').innerHTML = `<tr><td colspan="6" class="error-text">${esc(error.message)}</td></tr>`;
    document.querySelector('#symbol-manager-summary').textContent = 'No se pudo cargar la familia.';
  }
}

document.querySelector('#inventory-symbols').addEventListener('click', event => {
  const button = event.target.closest('[data-manage-symbol]');
  if (button) openSymbolManager(String(button.dataset.manageSymbol || '')).catch(error => toast(error.message, true));
});

document.querySelectorAll('[data-symbol-close]').forEach(button => button.addEventListener('click', () => symbolDialog.close()));
document.querySelector('#symbol-set-rows').addEventListener('change', updateSymbolSelectionCount);
document.querySelector('#symbol-set-rows').addEventListener('click', async event => {
  const button = event.target.closest('[data-symbol-change-state]');
  if (!button) return;
  const row = managedSymbolSets[Number(button.dataset.symbolChangeState)];
  if (!row) return;
  button.disabled = true;
  try {
    if (row.quarantine_key) {
      const target = await askQuarantineTarget({
        title: `Cambiar estado de ${shortSetName(row.set_name)}`,
        detail: 'Elige cuarentena normal, degradación, OHLC ≠ every tick o reintegrar al pool.',
        current: row.reason_code,
      });
      if (!target) return;
      if (quarantineTargetIsTheSame(target, row.reason_code)) {
        toast(`${shortSetName(row.set_name)} ya está en «${exclusionReasonLabel(target)}».`);
        return;
      }
      const result = await postManager('requalify', {scope, quarantine_id: row.quarantine_key, reason_code: target});
      toast((target === 'pool' ? `${shortSetName(row.set_name)} reintegrado al pool.` : `${shortSetName(row.set_name)} movido a «${exclusionReasonLabel(target)}».`) + sharedOutcomeNote([result], false));
    } else {
      const plan = await planExclusion({
        setPath: row.set_path,
        setName: row.set_name,
        title: `Excluir ${shortSetName(row.set_name)}`,
        detail: 'Elige cuarentena normal, degradación, OHLC ≠ every tick o que no funcione en real.',
      });
      if (!plan) return;
      await runExclusion(plan, {scope, set_path: row.set_path, reason_code: plan.reasonCode});
      toast(`${shortSetName(row.set_name)} puesto en «${exclusionReasonLabel(plan.reasonCode)}».` + exclusionCountNote(plan));
    }
    await loadManagerState();
    await loadManagedSymbolSets(managedSymbol);
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});
document.querySelector('#symbol-select-all').addEventListener('change', event => {
  document.querySelectorAll('[data-symbol-set]:not(:disabled)').forEach(field => { field.checked = event.target.checked; });
  updateSymbolSelectionCount();
});

document.querySelector('#symbol-save-exclusions').addEventListener('click', async event => {
  if (!managedSymbol) return;
  event.currentTarget.disabled = true;
  try {
    setDisabledSymbol('disabled_symbols', managedSymbol, document.querySelector('#symbol-disabled').checked);
    await persistSettings();
    toast(`Disponibilidad de ${managedSymbol} guardada para construcción y mejoras.`);
  } catch (error) { toast(error.message, true); }
  finally { event.currentTarget.disabled = false; }
});

document.querySelector('#symbol-export-selected').addEventListener('click', async event => {
  const setPaths = [...document.querySelectorAll('[data-symbol-set]:checked')]
    .map(field => managedSymbolSets[Number(field.dataset.index)]?.set_path)
    .filter(Boolean);
  if (!setPaths.length) return;
  event.currentTarget.disabled = true;
  try {
    if (managerState.capabilities?.export_mode === 'download') {
      const data = await downloadManagerExport(
        'export-symbol-download', {scope, symbol: managedSymbol, set_paths: setPaths}, `SETS_${managedSymbol}.zip`,
      );
      toast(`Descargado ZIP con ${data.exported} set(s) de ${managedSymbol}${data.missing ? `; ${data.missing} omitidos` : ''}.`);
      return;
    }
    const selection = await postManager('choose-export-folder', {scope});
    if (selection.cancelled || !selection.folder) return;
    const data = await postManager('export-symbol', {
      scope, symbol: managedSymbol, set_paths: setPaths, destination: selection.folder,
    });
    toast(`Exportados ${data.exported} set(s) de ${managedSymbol} a ${data.folder}${data.missing?.length ? `; ${data.missing.length} omitidos` : ''}.`);
  } catch (error) { toast(error.message, true); }
  finally { updateSymbolSelectionCount(); }
});

function largestGroup(summary) {
  const entries = Object.entries(summary || {});
  if (!entries.length) return '—';
  const [name, data] = entries.sort((a, b) => Number(b[1].unit_pct || 0) - Number(a[1].unit_pct || 0))[0];
  return `${name} ${number(data.unit_pct, 1)}%`;
}

// Exposición abierta agregada del peor día. Es informativa: el riesgo aplicado
// sigue siendo máx(cerrado, flotante máximo individual). Solo se muestra cuando
// contradice ese máximo, que es cuando dice algo.
function overlapNote(audit) {
  if (!audit || !audit.overlap_detected || !audit.exceeds_declared) return '';
  return `<small class="overlap-alert">${number(audit.coincident_sets)}/${number(audit.active_sets)} hundidas a la vez el ${esc(audit.worst_day)}: agregado ${number(audit.measured_aggregate, 2)} vs ${number(audit.worst_single, 2)} de la peor sola (informativo)</small>`;
}

function renderProposals() {
  const proposals = managerState.proposals || [];
  const area = document.querySelector('#proposal-area');
  area.hidden = !proposals.length;
  if (!proposals.length) { proposalMembers = []; return; }
  if (!proposals.some(item => item.key === selectedProposal)) selectedProposal = proposals[0].key;
  document.querySelector('#proposal-cards').innerHTML = proposals.map(proposal => {
    const result = proposal.result || {};
    const stress = result.stress_bootstrap || {};
    const margin = result.margin_summary || {};
    const improvement = result.seasonal_validation?.portfolio_improvement || {};
    const stressComparison = improvement.stress_comparison || {};
    const changed = result.changed_allocations ?? (proposal.diff || []).filter(row => row.state !== 'SIN CAMBIO').length;
    const adjusted = proposal.auto_adjusted_valley ? ` · objetivo ajustado ${number(proposal.requested_valley_dd_pct, 2)}% → ${number(proposal.adjusted_valley_dd_pct, 2)}%` : '';
    return `<button type="button" class="proposal-card ${proposal.key === selectedProposal ? 'selected' : ''} ${stress.alert ? 'stress-alert' : ''}" onclick="selectProposal('${esc(proposal.key)}')">
      <span>${esc(proposal.label)}${adjusted}</span><strong>${number(result.total_net_profit)}</strong>
      <small>${number(result.active_strategies)} estrategias · ${number(result.total_units)} uds. · ${largestGroup(result.group_summary)}</small>
      <small>DD riesgo máx. ${number(result.actual_valley_dd, 2)} / ${number(result.target_valley_dd, 2)} (${number(result.valley_usage_pct, 1)}%) · máx(cerrado ${number(result.actual_closed_valley_dd, 2)}, flotante ${number(result.floating_dd_buffer, 2)})</small>
      ${overlapNote(result.floating_overlap_audit)}
      <small>Margen DD nominal ${number(result.nominal_valley_margin, 2)} / ${number(result.nominal_valley_dd, 2)} (${number(result.nominal_valley_margin_pct, 1)}%)</small>
      <small>DD puntual ${number(result.actual_point_dd, 2)}${result.enforce_point_dd ? ` / ${number(result.target_point_dd, 2)}` : ' informativo'}</small>
      <small>Stress P50 ${number(stress.valley_dd_p50, 2)} · P95 ${number(stress.valley_dd_p95, 2)}${stress.alert ? ' · ALERTA' : ''}</small>
      <small>P&gt;nominal ${number(stress.probability_exceed_nominal_pct, 1)}% · P&gt;efectivo ${number(stress.probability_exceed_effective_pct, 1)}%</small>
      <small>Margen ${number(margin.total, 2)} / ${number(margin.limit, 2)} (${number(margin.usage_pct, 1)}%) · reserva ${number(proposal.reserve_pct, 1)}%</small>
      ${improvement.verdict ? `<small>Base original: ${number(improvement.original_count)} intactas · +${number(improvement.added_count)} · beneficio/DD ${Number(improvement.efficiency_gain_pct) >= 0 ? '+' : ''}${number(improvement.efficiency_gain_pct, 2)}%</small>` : ''}
      ${improvementStressText(stressComparison) ? `<small>${esc(improvementStressText(stressComparison))}</small>` : ''}
      ${improvement.target_portfolio_type_label ? `<small>Mejora solicitada: ${esc(improvement.target_portfolio_type_label)} · origen #${number(improvement.source_portfolio_id)} · nuevo portafolio</small>` : ''}
      <small>${changed} asignaciones modificadas</small>
    </button>`;
  }).join('');
  renderSelectedProposal();
}

function selectProposal(key) { selectedProposal = key; renderProposals(); }

function renderSelectedProposal() {
  const proposal = (managerState.proposals || []).find(item => item.key === selectedProposal);
  if (!proposal) return;
  const result = proposal.result || {};
  proposalMembers = result.allocations || [];
  const proposalRecentTotal = proposalMembers.reduce((total, member) => total + recentContribution(member), 0);
  document.querySelector('#proposal-members').innerHTML = proposalMembers.length ? proposalMembers.map((member, index) => `<tr><td title="${esc(member.set_id)}">${esc((member.set_path || member.set_id || '').split(/[\\/]/).pop())}</td><td><strong>${esc(member.symbol)}</strong></td><td>${esc(member.timeframe || '')}</td><td>${number(member.units)}</td><td>${number(member.lot, 2)}</td><td>${number(member.net_profit_contribution)}</td><td>${number(member.standalone_valley_dd, 2)}</td>${historicalDdCell(member)}<td title="Peor periodo: ${esc(member.floating_dd_source || '—')} · balance ${number(member.max_balance_dd_001, 2)} · equity ${number(member.max_equity_dd_001, 2)} por 0.01">${number(member.standalone_floating_dd, 2)}</td><td>${recentContributionText(member, proposalRecentTotal)}</td><td>${number(member.standalone_point_dd, 2)}</td><td>${number(member.margin_required, 2)}${member.margin_pct ? ` (${number(member.margin_pct, 1)}%)` : ''}</td><td><button type="button" class="danger table-action" onclick="excludeStrategy('proposal',${index})">Excluir</button></td></tr>`).join('') : '<tr><td colspan="13">Sin asignaciones.</td></tr>';
  const diff = proposal.diff || [];
  document.querySelector('#proposal-diff-section').hidden = !diff.length;
  document.querySelector('#proposal-diff').innerHTML = diff.map(row => `<tr><td><span class="change-state ${row.state.toLowerCase().replace(' ', '-')}">${esc(row.state)}</span></td><td title="${esc(row.set_path)}">${esc(row.set_name)}</td><td>${esc(row.symbol)}</td><td>${number(row.old_units)}</td><td>${number(row.new_units)}</td><td>${number(row.delta_units)}</td><td>${number(row.old_lot, 2)}</td><td>${number(row.new_lot, 2)}</td></tr>`).join('');
  document.querySelector('#proposal-warnings').textContent = (result.warnings || []).join(' · ');
}

async function loadManagerState(focusProposals = false) {
  if (!nodeId) return;
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    managerState = data;
    hydrate(data.settings || {});
    jobBadge(data.job || {}, data.task || {});
    renderInventory();
    renderProposals();
    if (focusProposals && data.proposals?.length) {
      requestAnimationFrame(() => document.querySelector('#proposal-area').scrollIntoView({behavior: 'smooth', block: 'start'}));
    }
    handleTaskTransition(data.task || {});
    if (data.job?.status === 'failed') toast(data.job.error || 'Falló el cálculo', true);
  } catch (error) { jobBadge({status: 'failed'}); toast(error.message, true); }
}

async function postManager(action, payload) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
  const data = await jsonResponse(response);
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function downloadManagerExport(action, payload, fallbackName) {
  const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/${action}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const data = await jsonResponse(response);
    throw new Error(data.error || response.statusText);
  }
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = match?.[1] || fallbackName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
  return {
    exported: Number(response.headers.get('X-Exported-Files') || response.headers.get('X-Exported-Sets') || 0),
    missing: Number(response.headers.get('X-Missing-Sets') || 0),
  };
}

async function downloadPortfolioExport(portfolioId) {
  return downloadManagerExport(
    'export-download', {scope, portfolio_id: portfolioId}, `PORTAFOLIO_${portfolioId}.zip`,
  );
}

function persistSettings(notify = false) {
  const payload = formPayload();
  settingsSaveQueue = settingsSaveQueue.catch(() => {}).then(() => postManager('settings', payload));
  return settingsSaveQueue.then(data => {
    // Los grupos permitidos y la exclusión de sets usados filtran el inventario:
    // el guardado devuelve la tabla ya recalculada para que marcar una casilla la
    // actualice sin recargar el estado entero, que rehidrataría el formulario.
    if (data.settings) managerState.settings = data.settings;
    if (data.inventory) { managerState.inventory = data.inventory; renderInventory(); }
    if (notify) toast('Configuración guardada.');
    return data;
  });
}

function scheduleSettingsSave() {
  if (settingsSaveTimer) clearTimeout(settingsSaveTimer);
  settingsSaveTimer = setTimeout(() => {
    settingsSaveTimer = null;
    if (!form.checkValidity()) return;
    persistSettings().catch(error => toast(`No se pudo guardar la configuración: ${error.message}`, true));
  }, 500);
}

async function withSaveOverlay(title, detail, operation) {
  const overlay = document.querySelector('#save-overlay');
  document.querySelector('#save-overlay-title').textContent = title;
  document.querySelector('#save-overlay-detail').textContent = detail;
  overlay.hidden = false;
  document.body.setAttribute('aria-busy', 'true');
  try {
    return await operation();
  } finally {
    overlay.hidden = true;
    document.body.removeAttribute('aria-busy');
  }
}

form.addEventListener('change', scheduleSettingsSave);
form.elements.active_portfolios_only.addEventListener('change', syncActivePortfolioFilter);

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (settingsSaveTimer) { clearTimeout(settingsSaveTimer); settingsSaveTimer = null; }
  try { await postManager('generate', formPayload(true)); selectedProposal = null; await loadManagerState(); toast('Cálculo iniciado en el manager.'); }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#stop-calculation').addEventListener('click', async () => {
  try {
    await postManager('stop', {scope});
    await loadTaskState();
    toast('Detención solicitada.');
  } catch (error) { toast(error.message, true); }
});

document.querySelector('#save-settings').addEventListener('click', async () => {
  if (settingsSaveTimer) { clearTimeout(settingsSaveTimer); settingsSaveTimer = null; }
  if (!form.reportValidity()) return;
  try {
    await withSaveOverlay(
      'Guardando configuración',
      'Persistiendo los ajustes de este nodo y tipo de portafolio…',
      () => persistSettings(),
    );
    toast('Configuración guardada.');
    loadManagerState().catch(error => toast(`Configuración guardada, pero no se pudo actualizar la vista: ${error.message}`, true));
  }
  catch (error) { toast(error.message, true); }
});

document.querySelector('#portfolio-log').addEventListener('click', async () => {
  try {
    const data = await postManager('log', {scope, lines: 1000});
    document.querySelector('#portfolio-log-title').textContent = data.path || 'Salida del cálculo';
    document.querySelector('#portfolio-log-content').textContent = (data.lines || []).join('\n');
    document.querySelector('#portfolio-log-dialog').showModal();
  } catch (error) { toast(error.message, true); }
});

document.querySelector('#reset-settings').addEventListener('click', () => {
  hydrate({capital: 10000, valley_dd_pct: 10, portfolio_type: 'balanced', top_k_per_symbol: 3, max_total_candidates: 30, min_trades_2020_2026: 100, min_strategy_recent_contribution_pct: 5, max_sets_per_symbol: 1, dd_reserve_pct: 10, search_restarts: 4, margin_profile: 'ictrading', account_leverage: 1000, max_margin_pct: 100, max_pair_corr: .35, max_downside_corr: .25, max_dd_overlap: .35, max_portfolio_corr: .5, run_local_search: true, deep_optimization: true, experimental_full_search: false, engine_v3: false, use_correlation: true, active_portfolios_only: false, exclude_used_sets: true, exclude_excluded_families: false, include_accepted_seeds: false, allowed_asset_groups: groups});
  if (managerState.settings) {
    managerState.settings.disabled_symbols = [];
  }
  toast('Valores restablecidos; pulsa Guardar configuración para persistirlos.');
});

document.querySelector('#save-proposal').addEventListener('click', async () => {
  if (!selectedProposal) return;
  const operation = managerState.job?.operation || 'generate';
  const title = operation === 'reoptimize' ? 'Aplicando reoptimización' : operation === 'complete' ? 'Aplicando sustitución' : operation === 'improve' ? 'Guardando mejora como otro portafolio' : 'Guardando portafolio';
  const detail = operation === 'improve' ? `Creando una mejora del portafolio #${managerState.job?.portfolio_id} en el modo elegido…` : operation === 'generate' ? 'Guardando la propuesta seleccionada y sus estrategias…' : `Actualizando el portafolio #${managerState.job?.portfolio_id || selectedId}…`;
  try {
    const data = await withSaveOverlay(title, detail, () => postManager('save', {scope, proposal_key: selectedProposal}));
    selectedProposal = null;
    const check = data.manual_check || {};
    const checkText = check.status === 'queued' ? ' Comprobación manual encolada.'
      : check.status === 'started' ? ' Comprobación manual iniciada.'
        : check.status === 'skipped' ? ' No había estrategias nuevas que comprobar.'
          : check.status === 'failed' ? ` No se pudo iniciar la comprobación manual: ${check.error}` : '';
    toast(`Portafolio #${data.portfolio_id} guardado.${checkText}`, check.status === 'failed');
    Promise.all([loadManagerState(), loadPortfolios(data.portfolio_id)]).catch(error => {
      toast(`Portafolio #${data.portfolio_id} guardado, pero no se pudo actualizar la vista: ${error.message}`, true);
    });
  } catch (error) { toast(error.message, true); }
});

async function excludeStrategy(source, index) {
  const member = source === 'proposal' ? proposalMembers[index] : detailMembers[index];
  if (!member) return;
  const setName = member.set_name || (member.set_path || member.set_id || '').split(/[\\/]/).pop();
  const saved = source === 'detail';
  const message = saved
    ? `${setName} se pondrá en cuarentena. El portafolio #${selectedId} no se modifica: sigue guardado con esta estrategia.`
    : `${setName} dejará de participar en futuras generaciones completas.`;
  const plan = await planExclusion({
    setPath: member.set_path || member.set_id, setName, title: `Excluir ${setName}`, detail: message,
    portfolioId: saved ? selectedId : null,
  });
  if (!plan) return;
  const verdict = plan.reasonCode === 'manual' ? '' : ` · ${exclusionReasonLabel(plan.reasonCode)}`;
  try {
    const affectedPortfolioId = selectedId;
    await withSaveOverlay(
      'Excluyendo estrategia',
      `Poniendo ${setName} en cuarentena…`,
      async () => {
        await runExclusion(plan, {scope, set_path: member.set_path || member.set_id, portfolio_id: saved ? affectedPortfolioId : null, reason_code: plan.reasonCode});
        selectedProposal = null;
        await Promise.all([loadManagerState(), loadPortfolios(saved ? affectedPortfolioId : null)]);
      },
    );
    toast(`${setName} puesta en cuarentena.` + verdict + exclusionCountNote(plan));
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
    const result = await postManager('requalify', {scope, quarantine_id: quarantineId, reason_code: target});
    toast((target === 'pool' ? 'Estrategia reintegrada al pool.' : `Estrategia movida a «${exclusionReasonLabel(target)}».`) + sharedOutcomeNote([result], false));
    await Promise.all([loadManagerState(), loadPortfolios(selectedId)]);
  } catch (error) { toast(error.message, true); }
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

async function excludeSelectedStrategies() {
  if (!selectedId || !selectedDetailMembers.size) return;
  const members = [...selectedDetailMembers].sort((a, b) => a - b).map(index => detailMembers[index]).filter(Boolean);
  if (!members.length) return;
  const count = members.length;
  const reasonCode = await askExclusionReason({
    title: `Excluir ${count} estrategia${count === 1 ? '' : 's'}`,
    detail: `Se pondrán ${count} estrategia${count === 1 ? '' : 's'} en cuarentena. El portafolio A/M/C #${selectedId} no se modifica: sigue guardado con ellas.`,
  });
  if (!reasonCode || !(await confirmSharedMembers(members, selectedId))) return;
  let shared = null;
  try {
    const affectedPortfolioId = selectedId;
    await withSaveOverlay(
      'Excluyendo estrategias',
      `Poniendo ${count} estrategia${count === 1 ? '' : 's'} en cuarentena…`,
      async () => {
        shared = await postManager('exclude', {scope, portfolio_id: affectedPortfolioId, set_paths: members.map(member => member.set_path || member.set_id), reason_code: reasonCode});
        selectedProposal = null;
        selectedDetailMembers.clear();
        await Promise.all([loadManagerState(), loadPortfolios(affectedPortfolioId)]);
      },
    );
    toast(`${count} estrategia${count === 1 ? '' : 's'} puesta${count === 1 ? '' : 's'} en cuarentena.` + sharedOutcomeNote([shared]));
  } catch (error) { toast(error.message, true); }
}

function renderList() {
  const rows = portfolioData.portfolios || [];
  document.querySelector('#portfolio-count').textContent = `${rows.length} portafolios`;
  listEl.innerHTML = rows.length ? rows.map(row => {
    const month = '';
    const shownVariant = row.display_variant_label ? ` · mostrando ${esc(row.display_variant_label)}` : '';
    return `<button class="portfolio-list-item ${row.id === selectedId ? 'selected' : ''}" onclick="loadDetail(${row.id})"><span><strong>#${row.id}${month}</strong>${row.alias ? `<small class="portfolio-alias">${esc(row.alias)}</small>` : ''}${PortfolioComparison.label(row) ? `<small class="improvement-label">${esc(PortfolioComparison.label(row))}</small>` : ''}<small>${esc(row.created_at)} · ${esc(row.portfolio_type || 'Sin tipo')}${shownVariant}${improvementPriorityText(row)}</small></span><span><strong>${number(row.total_net_profit)}</strong><small>${row.active_strategies}/${row.target_strategies || row.active_strategies} estrategias</small></span></button>`;
  }).join('') : '<div class="portfolio-empty">No hay portafolios guardados en esta sección.</div>';
}

function savedVariantPreferenceKey(portfolioId) {
  return `ubs-detail-variant:${nodeId}:${portfolioId}`;
}

function savedVariantPreference(portfolioId) {
  try { return localStorage.getItem(savedVariantPreferenceKey(portfolioId)) || ''; }
  catch { return ''; }
}

function rememberSavedVariant(portfolioId, key) {
  try { localStorage.setItem(savedVariantPreferenceKey(portfolioId), key); }
  catch { /* La vista sigue funcionando aunque el navegador bloquee storage. */ }
}

// Frente a la base del arreglo o de la mejora (`previous_portfolio_id`): si la
// estrategia entró en este portafolio y el lote que tenía allí. Sin base, nada.
function previousLotCells(member, previousId) {
  if (!previousId) return '';
  if (member.previous_lot == null) {
    return `<td title="No estaba en el portafolio #${previousId}"><strong>Sí</strong></td><td title="No estaba en el portafolio #${previousId}">—</td>`;
  }
  return `<td title="Ya estaba en el portafolio #${previousId}">No</td><td title="Lote en el portafolio #${previousId}">${number(member.previous_lot, 2)}</td>`;
}

function renderSavedVariant(portfolio, requestedKey = '') {
  const metrics = portfolio.metrics || {};
  const variants = metrics.variants || {};
  const order = (metrics.variant_order || ['aggressive', 'balanced', 'conservative'])
    .filter(key => variants[key]);
  const variantSelector = document.querySelector('#detail-variants');
  const isBundle = portfolio.portfolio_type === 'bundle' || metrics.portfolio_bundle;
  if (!isBundle || !order.length) {
    selectedDetailVariant = null;
    variantSelector.hidden = true;
    variantSelector.innerHTML = '';
  } else {
    // `metrics.selected_variant` identifica la base que fijó la composición
    // común A/M/C; no significa que sea el modo desplegado por el usuario.
    // Sin preferencia de vista empezamos por Agresivo, la primera variante del
    // bundle, y recordamos cualquier cambio por nodo y portafolio.
    const preferred = requestedKey || savedVariantPreference(portfolio.id);
    selectedDetailVariant = order.includes(preferred)
      ? preferred
      : (order.includes('aggressive') ? 'aggressive' : order[0]);
    const selected = selectedDetailVariant;
    variantSelector.hidden = false;
    variantSelector.innerHTML = order.map(key => {
      const candidateVariant = variants[key] || {};
      const summary = candidateVariant.summary || candidateVariant;
      const stress = candidateVariant.stress_bootstrap || {};
      return `<button type="button" class="proposal-card ${key === selected ? 'selected' : ''} ${stress.alert ? 'stress-alert' : ''}" onclick="selectSavedVariant('${esc(key)}')">
        <span>${esc(candidateVariant.label || key)}</span><strong>${number(summary.total_net_profit)}</strong>
        <small>${number(summary.active_strategies)} estrategias · ${number(summary.total_units)} uds. · ${number(summary.total_lot, 2)} lotes</small>
        <small>DD riesgo máx. ${number(summary.actual_valley_dd, 2)} / ${number(candidateVariant.target_valley_dd ?? portfolio.target_valley_dd, 2)} (${number(summary.valley_usage_pct, 1)}%)</small>
        <small>Stress P95 ${number(stress.valley_dd_p95, 2)}${stress.alert ? ' · ALERTA' : ''}</small>
      </button>`;
    }).join('');
  }

  const variant = selectedDetailVariant ? variants[selectedDetailVariant] || {} : {};
  const shown = selectedDetailVariant
    ? {...portfolio, ...variant, ...(variant.summary || {})}
    : portfolio;
  const stress = selectedDetailVariant ? variant.stress_bootstrap || {} : metrics.stress_bootstrap || {};
  const shownMetrics = selectedDetailVariant ? variant : metrics;
  const shownInputs = shownMetrics.inputs || {};
  const shownMargin = shownMetrics.margin_summary || {};
  const shownMarginProfile = String(shownInputs.margin_profile || shownMargin.profile
    || portfolioData.node?.broker || '').toLowerCase();
  const shownAccountLeverage = Number(shownInputs.account_leverage || shownMargin.account_leverage || 0);
  const shownLabel = selectedDetailVariant ? String(variant.label || selectedDetailVariant) : '';
  const listRow = (portfolioData.portfolios || []).find(row => Number(row.id) === Number(portfolio.id));
  if (listRow) Object.assign(listRow, {
    total_net_profit: shown.total_net_profit,
    active_strategies: shown.active_strategies,
    target_strategies: shown.target_strategies || shown.active_strategies,
    display_variant_label: shownLabel,
  });
  renderList();

  document.querySelector('#detail-metrics').innerHTML = [
    metric(number(portfolio.capital), 'Capital'),
    metric(number(shown.total_net_profit), 'Net total'),
    metric(number(shown.actual_valley_dd, 2), 'DD riesgo máx.', `máx(cerrado ${number(shown.actual_closed_valley_dd, 2)}, flotante ${number(shown.floating_dd_buffer, 2)}) · límite ${number(shown.target_valley_dd, 2)} · ${number(shown.valley_usage_pct, 1)}%`),
    metric(number(shown.actual_point_dd, 2), 'DD puntual', shown.enforce_point_dd ? `límite ${number(shown.target_point_dd, 2)}` : 'informativo'),
    metric(number(shown.total_lot, 2), 'Lote total'),
    metric(number(shown.total_units), 'Unidades'),
    metric(`${number(shown.active_strategies)}/${number(shown.target_strategies || shown.active_strategies)}`, 'Estrategias'),
    ...(shownMarginProfile === 'axi' ? [metric(
      shownAccountLeverage ? `1:${number(shownAccountLeverage)}` : 'Sin registrar',
      'Apalancamiento de cuenta',
      shownAccountLeverage ? 'Usado por el modelo de margen AXI' : 'Confírmalo al mejorar',
    )] : []),
    metric(stress.valley_dd_p95 != null ? number(stress.valley_dd_p95, 2) : '—', 'Stress P95', stress.alert ? 'ALERTA' : '', stress.alert),
  ].join('');
  const showing = shownLabel ? `Mostrando ${shownLabel}` : '';
  document.querySelector('#detail-note').textContent = [showing, friendlyReason(portfolio.stop_reason), shown.binding_constraint].filter(Boolean).join(' · ');
  detailMembers = selectedDetailVariant
    ? (portfolio.members || []).filter(member => member.variant_key === selectedDetailVariant)
    : (portfolio.members || []);
  document.querySelector('#detail-repair').hidden = !detailMembers.some(memberIsExcluded);
  // El lote que tenía cada estrategia en la base del arreglo o de la mejora.
  const previousId = Number(portfolio.previous_portfolio_id || 0);
  const previousHeader = document.querySelector('#detail-previous-lot-column');
  previousHeader.hidden = !previousId;
  previousHeader.title = previousId ? `Lote en el portafolio #${previousId}` : '';
  const introducedHeader = document.querySelector('#detail-introduced-column');
  introducedHeader.hidden = !previousId;
  introducedHeader.title = previousId ? `Sí: entró en este portafolio; no estaba en el #${previousId}` : '';
  // Verde: la estrategia ya la lleva el portafolio de esta línea que opera el
  // auditor; amarillo: es nueva frente a él. La excluida sigue en rojo.
  const activeLine = (portfolio.active_line_portfolio_ids || []).map(id => `#${id}`).join(', ');
  const lineLegend = document.querySelector('#detail-active-line');
  lineLegend.hidden = !activeLine;
  lineLegend.innerHTML = activeLine ? `<span class="line-kept">Verde</span>: ya está en ${esc(activeLine)}, el activo del auditor · <span class="line-new">Amarillo</span>: estrategia nueva` : '';
  const memberRowClass = member => memberIsExcluded(member) ? excludedRowClass(member)
    : member.active_line === 'kept' ? ' class="member-line-kept"'
    : member.active_line === 'new' ? ' class="member-line-new"' : '';
  const detailRecentTotals = detailMembers.reduce((totals, member) => {
    const key = member.variant_key || member.variant_label || 'default';
    totals[key] = (totals[key] || 0) + recentContribution(member);
    return totals;
  }, {});
  document.querySelector('#portfolio-members').innerHTML = detailMembers.length ? detailMembers.map((member, index) => {
    const seasonal = member.seasonal || {};
    const seasonalText = seasonal.year_count != null ? `${seasonal.positive_year_count}/${seasonal.year_count} años · ${seasonal.trades || 0} trades` : '—';
    const candidate = member.candidate_id || '—';
    const memberVariant = member.variant_key || member.variant_label || 'default';
    // Una ya excluida no se vuelve a marcar: excluirla otra vez sólo le
    // reescribiría el motivo que ya tiene.
    const selectorCell = isBundle ? `<td><input type="checkbox"${memberIsExcluded(member) ? ' disabled' : ''} aria-label="Seleccionar ${esc(member.set_name || member.set_id)}" onchange="toggleDetailSelection(${index},this.checked)"></td>` : '';
    const excludeAction = isBundle && !memberIsExcluded(member) ? '' : memberExclusionButton(member, 'detail', index);
    return `<tr${memberRowClass(member)}>${selectorCell}<td>${esc(member.variant_label || member.variant_key || '—')}</td><td>${esc(candidate)}</td><td title="${esc(member.set_id)}">${esc(member.set_name || member.set_id)}${excludedMemberChip(member)}</td><td><strong>${esc(member.symbol)}</strong></td><td>${esc(member.timeframe)}</td>${previousLotCells(member, previousId)}<td>${number(member.lot, 2)}</td><td>${number(member.net_profit_contribution)}</td><td>${number(member.standalone_valley_dd, 2)}</td>${historicalDdCell(member)}<td title="Peor periodo: ${esc(member.floating_dd_source || '—')} · balance ${number(member.max_balance_dd_001, 2)} · equity ${number(member.max_equity_dd_001, 2)} por 0.01">${number(member.standalone_floating_dd, 2)}</td><td>${recentContributionText(member, detailRecentTotals[memberVariant] || 0)}</td><td>${number(member.standalone_point_dd, 2)}</td><td title="Lev. ${number(member.margin_leverage)} · contrato ${number(member.margin_contract_size, 2)} · precio ${number(member.margin_price, 4)}">${number(member.margin_required, 2)}${member.margin_pct ? ` (${number(member.margin_pct, 1)}%)` : ''}</td><td>${esc(seasonalText)}</td><td><div class="table-actions"><button type="button" class="secondary table-action" onclick="openReport(${index})">Abrir reporte</button><button type="button" class="secondary table-action" onclick="exportMemberReports(${index})">Exportar reportes</button>${scope === 'full_history' ? `<button type="button" class="secondary table-action" onclick="testStrategy(${index})">Probar</button>` : ''}${excludeAction}</div></td></tr>`;
  }).join('') : '<tr><td colspan="18">Esta variante no tiene estrategias guardadas.</td></tr>';
  updateDetailSelection();
  const decisions = selectedDetailVariant && variant.label
    ? (portfolio.decisions || []).filter(row => String(row.reason || '').startsWith(`${variant.label}:`))
    : (portfolio.decisions || []);
  renderAudit({...portfolio, metrics: selectedDetailVariant ? variant : metrics, decisions});
}

function selectSavedVariant(key) {
  if (!currentDetail) return;
  rememberSavedVariant(currentDetail.id, key);
  selectedDetailMembers.clear();
  renderSavedVariant(currentDetail, key);
}

function renderAudit(portfolio) {
  const metrics = portfolio.metrics || {};
  const stress = metrics.stress_bootstrap || {};
  const margin = metrics.margin_summary || {};
  const strict = metrics.seasonal_validation || {};
  const improvement = strict.portfolio_improvement || {};
  const stressComparison = improvement.stress_comparison || {};
  document.querySelector('#detail-audit').innerHTML = [
    metric(number(stress.valley_dd_p50, 2), 'Bootstrap P50'),
    metric(number(stress.valley_dd_p95, 2), 'Bootstrap P95', stress.alert ? 'ALERTA DE ESTRÉS' : '', stress.alert),
    metric(`${number(stress.probability_exceed_nominal_pct, 1)}%`, 'P exceder DD nominal'),
    metric(`${number(stress.probability_exceed_effective_pct, 1)}%`, 'P exceder DD efectivo'),
    metric(number(margin.total, 2), 'Margen nominal', `${number(margin.usage_pct, 1)}% de ${number(margin.limit, 2)}`),
    metric(largestGroup(metrics.group_summary), 'Mayor grupo'),
    metric(strict.passed != null ? (strict.passed ? 'OK' : 'FAIL') : '—', 'Validación estricta', strict.best_month ? `mejor mes ${String(strict.best_month).padStart(2, '0')}` : ''),
    metric(improvement.verdict || '—', 'Mejora de base', improvement.verdict ? `${number(improvement.original_count)} originales intactas · +${number(improvement.added_count)} · beneficio/DD ${Number(improvement.efficiency_gain_pct) >= 0 ? '+' : ''}${number(improvement.efficiency_gain_pct, 2)}%` : ''),
    ...(portfolio.improvement_origin?.priority_label ? [metric(
      portfolio.improvement_origin.priority_label,
      'Prioridad de selección',
      `origen #${number(portfolio.improvement_origin.source_id)}${portfolio.improvement_origin.added_count == null ? '' : ` · +${number(portfolio.improvement_origin.added_count)} incorporadas`}`,
    )] : []),
    metric(stressComparison.status === 'completed' ? `${Number(stressComparison.probability_exceed_effective_delta_pp) >= 0 ? '+' : ''}${number(stressComparison.probability_exceed_effective_delta_pp, 1)} pp` : '—', 'Δ P exceder DD efectivo', stressComparison.status === 'completed' ? `P95 ${number(stressComparison.baseline?.valley_dd_p95, 2)} → ${number(stressComparison.improved?.valley_dd_p95, 2)}` : ''),
    ...(improvement.target_portfolio_type_label ? [metric(improvement.target_portfolio_type_label, 'Variante elegida para mejorar')] : []),
  ].join('');
  const decisions = portfolio.decisions || [];
  document.querySelector('#detail-decisions').innerHTML = decisions.length ? decisions.map(row => `<tr><td>${number(row.step)}</td><td>${esc(row.action)}</td><td>${esc((row.set_id || row.to_set_id || '').split(/[\\/]/).pop())}</td><td>${number(row.gain, 2)}</td><td>${number(row.valley_cost, 2)}</td><td>${number(row.score, 3)}</td><td>${esc(row.reason || '')}</td></tr>`).join('') : '<tr><td colspan="7">No hay decisiones guardadas.</td></tr>';
}

async function loadDetail(id) {
  selectedId = id;
  currentDetail = null;
  selectedDetailVariant = null;
  document.querySelector('#detail-compare-original').hidden = true;
  document.querySelector('#detail-improvement-origin').hidden = true;
  selectedDetailMembers.clear();
  renderList();
  emptyEl.hidden = true;
  detailEl.hidden = false;
  document.querySelector('#portfolio-members').innerHTML = '<tr><td colspan="18">Cargando detalle…</td></tr>';
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios/${id}?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const portfolio = data.portfolio;
    currentDetail = portfolio;
    const improvementLabel = PortfolioComparison.label(portfolio);
    const originBanner = document.querySelector('#detail-improvement-origin');
    const origin = portfolio.improvement_origin || {};
    const ancestry = Number(origin.depth) > 1 ? ` · raíz #${number(origin.root_id)} · nivel ${number(origin.depth)}` : '';
    originBanner.textContent = `${improvementLabel}${ancestry}`;
    originBanner.hidden = !improvementLabel;
    document.querySelector('#detail-compare-original').hidden = !PortfolioComparison.lineage(portfolio);
    document.querySelector('#detail-compare-original').disabled = false;
    const isBundle = portfolio.portfolio_type === 'bundle' || portfolio.metrics?.portfolio_bundle;
    document.querySelector('#detail-select-column').hidden = !isBundle;
    document.querySelector('#detail-exclude-selected').hidden = !isBundle;
    document.querySelector('#detail-title').textContent = `Portafolio #${portfolio.id}`;
    const alias = document.querySelector('#detail-alias');
    alias.textContent = portfolio.alias || '';
    alias.hidden = !portfolio.alias;
    document.querySelector('#detail-alias-edit').textContent = portfolio.alias ? 'Editar alias' : 'Añadir alias';
    document.querySelector('#detail-meta').textContent = portfolio.created_at;
    document.querySelector('#detail-type').textContent = portfolio.portfolio_type || 'sin tipo';
    renderSavedVariant(portfolio);
    // El botón de exportar los informes de la comprobación manual vive en
    // `portfolio_manual_check.js`, que sabe si ese portafolio tiene alguna.
    if (typeof refreshManualCheckReports === 'function') refreshManualCheckReports();
  } catch (error) { toast(error.message, true); }
}

async function loadPortfolios(preferredId = null) {
  if (!nodeId) { listEl.textContent = 'Falta seleccionar el nodo.'; return; }
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios?scope=${scope}`, {cache: 'no-store'});
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const rows = (data.portfolios || []).filter(row => !row.manual_portfolio);
    portfolioData = {...data, portfolios: rows};
    document.querySelector('#portfolio-title').textContent = data.node?.name || nodeId;
    document.querySelector('#portfolio-subtitle').textContent = `${data.node?.broker || ''} · ${data.node?.account_type || ''} · motor central`;
    document.querySelector('#portfolio-list-title').textContent = scopeLabel();
    selectedId = preferredId && rows.some(row => row.id === preferredId) ? preferredId : selectedId && rows.some(row => row.id === selectedId) ? selectedId : rows[0]?.id || null;
    renderList();
    if (selectedId) await loadDetail(selectedId); else { currentDetail = null; detailEl.hidden = true; emptyEl.hidden = false; }
  } catch (error) { listEl.innerHTML = `<div class="portfolio-empty error-text">${esc(error.message)}</div>`; toast(error.message, true); }
}

async function openReport(index) {
  const member = detailMembers[index];
  if (!member || !selectedId) return;
  const viewer = window.open('about:blank', '_blank');
  if (!viewer) { toast('El navegador bloqueó la ventana del reporte.', true); return; }
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/open-report`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scope, portfolio_id: selectedId, set_path: member.set_path}),
    });
    if (!response.ok) {
      const data = await jsonResponse(response);
      throw new Error(data.error || response.statusText);
    }
    const url = URL.createObjectURL(await response.blob());
    viewer.location.replace(url);
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (error) { viewer.close(); toast(error.message, true); }
}

async function exportMemberReports(index) {
  const member = detailMembers[index];
  if (!member || !selectedId) return;
  try {
    const data = await downloadManagerExport(
      'export-member-reports',
      {scope, portfolio_id: selectedId, set_path: member.set_path},
      `REPORTES_${member.set_name || member.symbol || selectedId}.zip`,
    );
    toast(`Exportados ${data.exported} reporte(s) de ${member.set_name || member.symbol}.`);
  } catch (error) { toast(error.message, true); }
}

// Aparta la estrategia en el Probador, para probarla antes de pasarla a real.
async function testStrategy(index) {
  const member = detailMembers[index];
  if (!member || !selectedId) return;
  try {
    const response = await fetch('/api/tester/add', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({node: nodeId, portfolio_id: selectedId, set_path: member.set_path || member.set_id}),
    });
    const data = await jsonResponse(response);
    if (!response.ok) throw new Error(data.error || response.statusText);
    const name = member.set_name || member.symbol;
    toast(data.item?.already ? `${name} ya estaba en el Probador.` : `${name} añadida al Probador.`);
  } catch (error) { toast(error.message, true); }
}

document.querySelector('#detail-alias-edit').addEventListener('click', async () => {
  if (!selectedId || !currentDetail) return;
  const entered = prompt(
    'Alias del portafolio (déjalo vacío para quitarlo):',
    currentDetail.alias || '',
  );
  if (entered === null) return;
  const alias = entered.trim().replace(/\s+/g, ' ');
  if (alias.length > 80) {
    toast('El alias no puede superar 80 caracteres.', true);
    return;
  }
  try {
    const portfolioId = selectedId;
    await postManager('alias', {scope, portfolio_id: portfolioId, alias});
    await loadPortfolios(portfolioId);
    toast(alias ? 'Alias guardado.' : 'Alias eliminado.');
  } catch (error) { toast(error.message, true); }
});

document.querySelector('#detail-exclude-selected').addEventListener('click', excludeSelectedStrategies);
document.querySelector('#detail-select-all').addEventListener('change', event => {
  selectedDetailMembers = event.target.checked ? new Set(detailMembers.map((_, index) => index)) : new Set();
  document.querySelectorAll('#portfolio-members input[type="checkbox"]').forEach(input => { input.checked = event.target.checked; });
  updateDetailSelection();
});
document.querySelector('#detail-delete').addEventListener('click', async () => {
  if (!selectedId || !confirm(`Se borrará el portafolio #${selectedId}; sus sets volverán a estar disponibles. ¿Continuar?`)) return;
  try {
    const portfolioId = selectedId;
    const data = await withSaveOverlay(
      'Enviando borrado',
      `Registrando el portafolio #${portfolioId} como tarea pendiente…`,
      () => postManager('delete', {scope, portfolio_id: portfolioId}),
    );
    managerState.task = data.task || {};
    taskStateObserved = true;
    lastTaskMarker = `${managerState.task.id}:${managerState.task.status}`;
    jobBadge(managerState.job || {}, managerState.task);
    toast(`Borrado del portafolio #${portfolioId} añadido a tareas pendientes.`);
  }
  catch (error) { toast(error.message, true); }
});
// El histórico OHLC guardado, en su propia pestaña: son dos tablas largas, una
// curva y el desglose de los valles, y no caben en el panel del detalle.
function openHistoryDetail(view) {
  if (!selectedId) return;
  const url = `/portfolio_history.html?node=${encodeURIComponent(nodeId)}`
    + `&portfolio=${encodeURIComponent(selectedId)}&scope=${encodeURIComponent(scope)}`
    + `&view=${encodeURIComponent(view)}`;
  const tab = window.open(url, '_blank');
  if (tab) tab.opener = null;
  else toast('El navegador bloqueó la pestaña del histórico. Permite ventanas emergentes para este manager.', true);
}
document.querySelector('#detail-history-strategy')
  .addEventListener('click', () => openHistoryDetail('strategy'));
document.querySelector('#detail-history-portfolio')
  .addEventListener('click', () => openHistoryDetail('portfolio'));
document.querySelector('#detail-export').addEventListener('click', async () => {
  if (!selectedId) return;
  const button = document.querySelector('#detail-export');
  button.disabled = true;
  try {
    if (managerState.capabilities?.export_mode === 'download') {
      const data = await downloadPortfolioExport(selectedId);
      toast(`Descargado ZIP con ${data.exported} set(s)${data.missing ? `; ${data.missing} omitidos` : ''}.`);
      return;
    }
    const selection = await postManager('choose-export-folder', {scope});
    if (selection.cancelled || !selection.folder) return;
    const data = await postManager('export', {scope, portfolio_id: selectedId, destination: selection.folder});
    toast(`Exportados ${data.exported} set(s) a ${data.folder}${data.missing?.length ? `; ${data.missing.length} omitidos` : ''}.`);
  }
  catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});

document.querySelector('#portfolio-import').addEventListener('click', async () => {
  const button = document.querySelector('#portfolio-import');
  button.disabled = true;
  try {
    // El selector va antes del velo: taparlo mientras se busca la carpeta seria
    // un estorbo. La pantalla de carga cubre solo la reconstruccion, que relee
    // los informes de cada estrategia y puede tardar.
    const origin = await pickPortfolioImportSource(scope, managerState.capabilities?.export_mode, postManager);
    if (!origin) return;
    const {label, ...request} = origin;
    const progress = portfolioImportProgress(label);
    let data = null;
    await withSaveOverlay(progress.title, progress.detail, async () => {
      data = await postManager('import', {scope: scope, ...request});
      await Promise.all([loadManagerState(), loadPortfolios(data.portfolio_id)]);
    });
    toast(describePortfolioImport(data));
  }
  catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});

document.querySelector('#portfolio-refresh').addEventListener('click', async () => { await Promise.all([loadManagerState(), loadPortfolios(selectedId)]); });
setupScope();
Promise.all([loadManagerState(true), loadPortfolios()]);
