const params = new URLSearchParams(location.search);
const nodeId = params.get('node') || '';
const form = document.querySelector('#manual-portfolio-form');
const input = document.querySelector('#manual-files');
let setDrafts = [];
let marketExperts = [];
let importedTimeframes = {};
let createdPortfolioId = null;
let historyPoll = null;

function toast(message, error = false) {
  const element = document.querySelector('#toast');
  element.textContent = message;
  element.className = error ? 'show error' : 'show';
  setTimeout(() => { element.className = ''; }, 4500);
}

function setKey(name) {
  return name.replace(/\.(?:html?|set)$/i, '').toLowerCase();
}

function applyImportedTimeframes() {
  let matched = 0;
  setDrafts.forEach(draft => {
    const timeframe = importedTimeframes[setKey(draft.file.name)];
    if (!timeframe) return;
    draft.timeframe = timeframe;
    draft.importedTimeframe = true;
    matched += 1;
  });
  const loaded = Object.keys(importedTimeframes).length;
  document.querySelector('#manual-timeframes-status').textContent = setDrafts.length
    ? `${matched} de ${setDrafts.length} sets actualizados · ${loaded - matched} filas del documento sin coincidencia`
    : `${loaded} temporalidades cargadas; se aplicarán al elegir la carpeta de sets.`;
}

function renderFiles() {
  const total = setDrafts.reduce((sum, draft) => sum + draft.file.size, 0);
  document.querySelector('#manual-file-count').textContent = setDrafts.length
    ? `${setDrafts.length} set(s) · ${(total / 1024).toLocaleString('es-ES', {maximumFractionDigits: 1})} KB`
    : 'La carpeta no contiene archivos .set';
  document.querySelector('#manual-file-list').innerHTML = setDrafts.map(
    (draft, index) => ManualSetDrafts.fieldsMarkup(draft, index, marketExperts, true),
  ).join('');
}

input.addEventListener('change', async () => {
  const files = [...(input.files || [])].filter(file => file.name.toLowerCase().endsWith('.set'));
  try {
    setDrafts = await Promise.all(files.map(ManualSetDrafts.readDraft));
    applyImportedTimeframes();
    renderFiles();
  } catch (error) {
    setDrafts = [];
    renderFiles();
    toast(`No se pudo leer la carpeta: ${error.message}`, true);
  }
});

document.querySelector('#manual-timeframes-button').addEventListener('click', () => {
  document.querySelector('#manual-timeframes-file').click();
});

document.querySelector('#manual-timeframes-file').addEventListener('change', async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    const content = await file.arrayBuffer();
    const bytes = new Uint8Array(content);
    let binary = '';
    for (let offset = 0; offset < bytes.length; offset += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    }
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-timeframes`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scope: 'full_history', content: btoa(binary)}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    importedTimeframes = data.timeframes || {};
    applyImportedTimeframes();
    renderFiles();
    toast(`${data.count || 0} temporalidades importadas.`);
  } catch (error) { toast(`No se pudieron importar las temporalidades: ${error.message}`, true); }
  finally { event.target.value = ''; }
});

document.querySelector('#manual-file-list').addEventListener('input', event => {
  if (ManualSetDrafts.updateDraft(setDrafts, event.target)) {
    const index = event.target.dataset.setIndex;
    renderFiles();
    document.querySelector(`[data-set-index="${index}"][data-set-field="expert"]`)?.focus();
  }
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!nodeId) return toast('Falta el nodo.', true);
  if (!setDrafts.length) return toast('Selecciona una carpeta con archivos .set.', true);
  if (setDrafts.some(draft => !draft.symbol || !draft.timeframe)) return toast('Revisa símbolo y timeframe de todos los sets.', true);
  if (setDrafts.reduce((sum, draft) => sum + draft.file.size, 0) > 35_000_000) return toast('La carpeta supera el límite de 35 MB.', true);
  const overlay = document.querySelector('#save-overlay');
  const button = document.querySelector('#manual-submit');
  overlay.hidden = false; button.disabled = true;
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-create`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scope: 'full_history', name: document.querySelector('#manual-name').value.trim(), portfolio_type: document.querySelector('#manual-mode').value, files: setDrafts.map(draft => ManualSetDrafts.uploadedSet(draft, true))}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    showCreated(data); toast(`Portafolio #${data.portfolio_id} creado.`);
  } catch (error) { toast(error.message, true); }
  finally { overlay.hidden = true; button.disabled = false; }
});

function showCreated(data) {
  createdPortfolioId = data.portfolio_id;
  ManualSetDrafts.setHistoryMode(Boolean(data.uses_market_experts));
  const section = document.querySelector('#manual-created');
  document.querySelector('#manual-created-title').textContent = `#${data.portfolio_id} · ${data.name}`;
  document.querySelector('#manual-created-count').textContent = `${data.strategies} estrategias`;
  // Fijo en pantalla y no sólo en el aviso: se crea una cartera entera de golpe
  // y la lista puede ser larga.
  const excluded = document.querySelector('#manual-already-excluded');
  excluded.textContent = alreadyExcludedNote(data.already_excluded).trim();
  excluded.hidden = !excluded.textContent;
  document.querySelector('#manual-audit-link').href = `/live_audit.html?node=${encodeURIComponent(nodeId)}&portfolio=${encodeURIComponent(data.portfolio_id)}`;
  document.querySelector('#manual-detail-link').href = `/manual_portfolios.html?node=${encodeURIComponent(nodeId)}&portfolio=${encodeURIComponent(data.portfolio_id)}`;
  section.hidden = false;
  section.scrollIntoView({behavior: 'smooth', block: 'center'});
}

function historyProgress(state, lines) {
  if (state === 'completed') return 100;
  const text = lines.join('\n');
  if (/Copiado a reports|Reportes encontrados/i.test(text)) return 92;
  const queued = Number(text.match(/Backtests en cola:\s*(\d+)/i)?.[1] || 0);
  const done = (text.match(/WORKER_JOB_DONE|Finalizado:/gi) || []).length;
  if (queued) return Math.min(88, 18 + Math.round(70 * done / queued));
  if (/MT5 sigue activo|Lanzando MT5/i.test(text)) return 45;
  return state === 'running' ? 18 : 8;
}

function paintHistory(state, lines = []) {
  const percent = historyProgress(state, lines);
  const labels = {queued: 'Histórico en cola', running: 'Generando histórico OHLC', completed: 'Histórico terminado', failed: 'El histórico ha fallado'};
  document.querySelector('#manual-history-status').hidden = false;
  document.querySelector('#manual-history-label').textContent = labels[state] || 'Preparando histórico';
  document.querySelector('#manual-history-percent').textContent = `${percent}%`;
  document.querySelector('#manual-history-progress').style.width = `${percent}%`;
  document.querySelector('#manual-history-detail').textContent = lines.slice(-2).join(' · ') || 'Esperando información del nodo…';
  document.querySelector('#manual-history-button').disabled = ['queued', 'running'].includes(state);
}

async function pollHistory() {
  try {
    const [statusResponse, logResponse] = await Promise.all([fetch('/api/nodes', {cache: 'no-store'}), fetch(`/api/nodes/${encodeURIComponent(nodeId)}/logs?lines=120`, {cache: 'no-store'})]);
    const statusData = await statusResponse.json();
    const logData = await logResponse.json();
    const node = (statusData.nodes || []).find(item => (item.manager_node?.id || item.node?.id) === nodeId) || {};
    const job = node.job || node.status?.job || {};
    const matches = job.job_type === 'manual_history' && Number((job.request || {}).portfolio_id) === Number(createdPortfolioId);
    const state = matches ? (job.state || job.status || 'running') : 'queued';
    paintHistory(state, logData.lines || []);
    if (['completed', 'failed', 'interrupted'].includes(state)) { clearInterval(historyPoll); historyPoll = null; }
  } catch (error) { document.querySelector('#manual-history-detail').textContent = `No se pudo consultar el estado: ${error.message}`; }
}

function monitorHistory(initialState) {
  paintHistory(initialState, []);
  if (historyPoll) clearInterval(historyPoll);
  pollHistory();
  historyPoll = setInterval(pollHistory, 1500);
}

async function loadHistoryDefaults() {
  if (!nodeId) return;
  try {
    const data = await ManualSetDrafts.loadDefaults(nodeId);
    marketExperts = data.market_experts || [];
    if (setDrafts.length) renderFiles();
    document.querySelector('#manual-from-date').value = data.from_date || '';
    document.querySelector('#manual-to-date').value = data.to_date || '';
  } catch (error) { toast(error.message, true); }
}

document.querySelector('#manual-history-button').addEventListener('click', async () => {
  if (!createdPortfolioId) return;
  const button = document.querySelector('#manual-history-button');
  button.disabled = true;
  try {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-history`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scope: 'full_history', portfolio_id: createdPortfolioId, from_date: document.querySelector('#manual-from-date').value.trim(), to_date: document.querySelector('#manual-to-date').value.trim(), use_multiterminal: ManualSetDrafts.useMultiterminal()}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    toast(data.queued ? 'Histórico OHLC añadido a la cola.' : 'Histórico OHLC iniciado.');
    monitorHistory(data.queued ? 'queued' : 'running');
  } catch (error) { toast(error.message, true); }
  finally { if (!historyPoll) button.disabled = false; }
});

document.querySelector('#manual-node').textContent = nodeId || 'Nodo no indicado';
document.querySelector('#manual-list-link').href = `/manual_portfolios.html?node=${encodeURIComponent(nodeId)}`;
loadHistoryDefaults();
