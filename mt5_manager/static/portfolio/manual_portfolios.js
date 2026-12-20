const params = new URLSearchParams(location.search);
const nodeId = params.get('node') || '';
let selectedId = Number(params.get('portfolio') || 0);
let portfolios = [];
let historyTimer = null;
let historyJobId = '';
let historyQueueId = '';
let historyRequestedAt = 0;
let historyPortfolioId = 0;
let historySupportsSelection = false;
let submittedHistoryTarget = '';
let detailView = 'strategy';
let selectedPortfolio = null;
const selectedSetPaths = new Set();
let memberChangeRunning = false;
let pendingUpload = null;
const inventory = document.querySelector('#manual-inventory');
const uploadForm = document.querySelector('#manual-upload-form');
const uploadList = document.querySelector('#manual-upload-list');
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'})[char]);
const number = value => Number(value || 0).toLocaleString('es-ES', {minimumFractionDigits:2, maximumFractionDigits:2});

function toast(message, error=false) {
  const element=document.querySelector('#toast'); element.textContent=message;
  element.className=error?'show error':'show'; setTimeout(()=>{element.className='';},4500);
}

function renderSummary() {
  const strategies=portfolios.reduce((sum,row)=>sum+Number(row.active_strategies||0),0);
  const values=[[portfolios.length,'Portafolios'],[strategies,'Estrategias'],['OHLC','Modelo histórico'],['Auditorías','Destino']];
  document.querySelector('#manual-summary').innerHTML=values.map(([value,label])=>`<div class="metric"><strong>${value}</strong><span>${label}</span></div>`).join('');
}

function renderList() {
  document.querySelector('#manual-inventory-count').textContent=String(portfolios.length);
  inventory.innerHTML=portfolios.length?portfolios.map(row=>`<button class="portfolio-list-item${Number(row.id)===selectedId?' selected':''}" data-id="${row.id}"><span><strong>#${row.id} · ${esc(row.alias||row.name)}</strong><small>${esc(row.created_at||'')}</small></span><span><b>${Number(row.active_strategies||0)}</b><small>estrategias</small></span></button>`).join(''):'<p class="portfolio-empty">Todavía no hay portafolios manuales.</p>';
}

const detailMetric=(value,label)=>`<div class="detail-metric"><strong>${value}</strong><span>${label}</span></div>`;

function auditOperation(member, exclusions) {
  return exclusions?.[member.set_path] ? 'reinstate' : member.excluded_since ? '' : 'exclude';
}

function selectableMembers() {
  return (selectedPortfolio?.members || []).filter(member => member.set_path);
}

function selectedMembers(operation) {
  const exclusions = selectedPortfolio?.metrics?.inputs?.manual_audit_exclusions;
  return selectableMembers().filter(member => selectedSetPaths.has(member.set_path)
    && (!operation || auditOperation(member, exclusions) === operation));
}

function historyTarget(count) {
  return count ? `Histórico para ${count} ${count === 1 ? 'set seleccionado' : 'sets seleccionados'}.`
    : 'Histórico para todos los sets del portafolio.';
}

function syncMemberSelection() {
  const members = selectableMembers();
  const chosen = selectedMembers();
  const all = document.querySelector('#manual-select-all');
  all.checked = members.length > 0 && chosen.length === members.length;
  all.indeterminate = chosen.length > 0 && !all.checked;
  all.disabled = memberChangeRunning || !members.length;
  document.querySelectorAll('#manual-members input, #manual-members button').forEach(element => {
    if (element.matches('input[type="checkbox"]')) element.checked = selectedSetPaths.has(element.dataset.setPath);
    const date = element.matches('[data-save-audit-start]') ? element.parentElement.querySelector('input') : null;
    element.disabled = memberChangeRunning || (date !== null && date.value === date.defaultValue);
  });
  document.querySelector('#manual-selection-count').textContent = `${chosen.length} de ${members.length} seleccionados`;
  document.querySelector('#manual-remove-selected').disabled = memberChangeRunning || !chosen.length;
  for (const operation of ['exclude', 'reinstate']) {
    document.querySelector(`#manual-${operation}-selected`).disabled = memberChangeRunning || !selectedMembers(operation).length;
  }
  document.querySelector('#manual-history-target').textContent =
    historyPortfolioId === selectedId && submittedHistoryTarget ? submittedHistoryTarget : historyTarget(chosen.length);
  ManualSetDrafts.setHistoryMode((chosen.length ? chosen : members).some(member => member.market_expert));
}

function memberActions(member, exclusions) {
  const attributes = `data-set-path="${esc(member.set_path)}"`;
  const removal = `<button type="button" class="danger manual-remove-set" ${attributes}>Eliminar set</button>`;
  const operation = auditOperation(member, exclusions);
  const audit = operation ? `<button type="button" class="secondary" data-audit-operation="${operation}" ${attributes}>${
    operation === 'exclude' ? 'Excluir de auditoría' : 'Reintegrar'}</button>` : '';
  return `<div class="table-actions">${audit}${removal}</div>`;
}

function memberAuditStart(member) {
  if (!member.set_path) return '';
  return `<div class="table-actions"><input type="date" data-audit-start value="${esc(member.audit_started_on || '')}"
    aria-label="Inicio de uso de ${esc(member.set_name)}" title="La auditoría compara las operaciones del tester abiertas a partir de este día">
    <button type="button" class="secondary" data-save-audit-start data-set-path="${esc(member.set_path)}" disabled>Guardar</button></div>`;
}

function renderMembers(portfolio) {
  const reports=new Map((portfolio.history?.strategies||[]).map(item=>[String(item.set_id),item]));
  const exclusions = portfolio.metrics?.inputs?.manual_audit_exclusions;
  document.querySelector('#manual-members').innerHTML=(portfolio.members||[]).map(member=>{
    const report=reports.get(String(member.set_id))||{};
    const period=report.period_start?`${esc(report.period_start)} – ${esc(report.period_end)}`:'Histórico pendiente';
    const expert=member.market_expert?.replace(/\.ex5$/i, '') || ManualSetDrafts.defaultExpert;
    const date = exclusionDateText(member);
    const badge = date ? `<small class="member-excluded-chip">Excluida ${esc(date)}</small>`
      : member.excluded_elsewhere ? `<small class="member-excluded-chip">Ya excluida ${esc(exclusionDateText(member.excluded_elsewhere))}</small>` : '';
    const checkbox = member.set_path ? `<input type="checkbox" data-set-path="${esc(member.set_path)}" aria-label="Seleccionar ${esc(member.set_name)}">` : '';
    return `<tr${date ? ' class="member-excluded"' : ''}><td>${checkbox}</td><td><strong>${esc(member.set_name)}</strong>${badge}</td><td>${memberAuditStart(member)}</td><td>${esc(expert)}</td><td>${esc(report.symbol||member.symbol)}</td><td>${esc(report.timeframe||member.timeframe)}</td><td>${number(member.lot)}</td><td>${period}</td><td>${report.trades??'—'}</td><td>${report.net_profit==null?'—':number(report.net_profit)}</td><td>${report.max_drawdown==null?'—':number(report.max_drawdown)}</td><td>${report.historical_dd_001==null?'—':number(report.historical_dd_001)}</td><td>${report.win_rate==null?'—':`${number(report.win_rate)}%`}</td><td>${report.profit_factor==null?'—':number(report.profit_factor)}</td><td>${esc(report.history_quality||'—')}</td><td>${memberActions(member, exclusions)}</td></tr>`;
  }).join('');
}

function renderMonthly(history) {
  const strategies=history?.strategies||[]; const section=document.querySelector('#manual-monthly-section');
  section.hidden=!strategies.length;
  document.querySelector('#manual-monthly').innerHTML=strategies.map(item=>{
    const rows=Object.entries(item.monthly||{}).map(([year,months])=>`<tr><th>${year}</th>${Array.from({length:12},(_,index)=>`<td>${number(months[String(index+1)]||0)}</td>`).join('')}</tr>`).join('');
    const heads=['Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic'].map(month=>`<th>${month}</th>`).join('');
    return `<h4>${esc(item.set_name)}</h4><div class="universe-table-wrap"><table class="universe-table manual-monthly-table"><thead><tr><th>Año</th>${heads}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }).join('');
}

function combinedMonthly(strategies) {
  const combined={};
  strategies.forEach(strategy=>Object.entries(strategy.monthly||{}).forEach(([year,months])=>{
    combined[year]??={};
    Object.entries(months||{}).forEach(([month,value])=>{
      combined[year][month]=(combined[year][month]||0)+Number(value||0);
    });
  }));
  return combined;
}

function renderPortfolioDetail(history) {
  const strategies=history?.strategies||[]; const monthly=combinedMonthly(strategies);
  const starts=strategies.map(item=>item.period_start).filter(Boolean).sort();
  const ends=strategies.map(item=>item.period_end).filter(Boolean).sort();
  document.querySelector('#manual-portfolio-period').textContent=strategies.length
    ? `${strategies.length} históricos combinados · periodo ${starts[0]||'—'} – ${ends.at(-1)||'—'}`
    : 'Todavía no hay históricos que combinar.';
  // La curva y los valles son los mismos que los del detalle de un portafolio
  // UBS guardado, así que los pinta la misma primitiva.
  PortfolioCurveView.renderCurve(document.querySelector('#manual-portfolio-chart'), history?.curve);
  PortfolioCurveView.mountValleys(document.querySelector('#manual-portfolio-valleys'), history?.valleys);
  document.querySelector('#manual-portfolio-monthly').innerHTML=Object.entries(monthly).sort(([a],[b])=>a.localeCompare(b)).map(([year,months])=>{
    const values=Array.from({length:12},(_,index)=>Number(months[String(index+1)]||0));
    return `<tr><th>${esc(year)}</th>${values.map(value=>`<td>${number(value)}</td>`).join('')}<td><strong>${number(values.reduce((sum,value)=>sum+value,0))}</strong></td></tr>`;
  }).join('')||'<tr><td colspan="14">Sin resultados mensuales disponibles.</td></tr>';
}

function showDetailView(view) {
  detailView=view;
  document.querySelector('#manual-strategy-detail').hidden=view!=='strategy';
  document.querySelector('#manual-portfolio-detail').hidden=view!=='portfolio';
  document.querySelector('#manual-strategy-tab').classList.toggle('secondary',view!=='strategy');
  document.querySelector('#manual-portfolio-tab').classList.toggle('secondary',view!=='portfolio');
}

function showDetailStatus(message, loading=false) {
  document.querySelector('#manual-detail').hidden=true;
  const status=document.querySelector('#manual-empty');
  status.hidden=false; status.classList.toggle('loading',loading);
  document.querySelector('#manual-loading-spinner').hidden=!loading;
  document.querySelector('#manual-empty-text').textContent=message;
}

// Cuántos sets de la composición actual siguen sin reporte OHLC. `expected` es
// el número de miembros y `available` los que encontraron su HTML, así que la
// resta nombra exactamente lo que falta por generar: es la señal que deja un
// alta de sets, y la que decide si la cartera puede volver a operar en real.
function pendingHistory(history) {
  return Math.max(0,(history.expected||0)-(history.available||0));
}

function historyNote(history) {
  const missing=pendingHistory(history);
  if(missing) return `Faltan ${missing} histórico${missing===1?'':'s'} OHLC de esta composición. Genera el histórico antes de volver a marcar el portafolio como operando en real: hasta entonces la expectativa de la cuenta mide menos estrategias de las que opera.`;
  return history.available?'Resultados leídos de los reportes OHLC generados por el nodo.':'Todavía no se encontró ningún reporte histórico para esta composición.';
}

function renderDetail(portfolio) {
  selectedPortfolio=portfolio;
  const paths = new Set(selectableMembers().map(member => member.set_path));
  for (const path of selectedSetPaths) {
    if (!paths.has(path)) selectedSetPaths.delete(path);
  }
  const history=portfolio.history||{};
  document.querySelector('#manual-empty').hidden=true; document.querySelector('#manual-detail').hidden=false;
  document.querySelector('#manual-detail-title').textContent=`#${portfolio.id} · ${portfolio.alias||portfolio.name}`;
  document.querySelector('#manual-detail-meta').textContent=`${portfolio.created_at||''} · ${portfolio.members?.length||0} estrategias`;
  document.querySelector('#manual-detail-mode').textContent=portfolio.portfolio_type||'balanced';
  document.querySelector('#manual-audit-link').href=`/live_audit.html?node=${encodeURIComponent(nodeId)}&portfolio=${portfolio.id}`;
  document.querySelector('#manual-history-metrics').innerHTML=[detailMetric(number(history.net_profit),'Beneficio neto'),detailMetric(number(history.max_drawdown),'DD máximo combinado'),detailMetric(history.trades||0,'Operaciones'),detailMetric(`${history.available||0}/${history.expected||0}`,'Históricos disponibles')].join('');
  document.querySelector('#manual-history-note').textContent=historyNote(history);
  renderMembers(portfolio); syncMemberSelection();
  renderMonthly(history); renderPortfolioDetail(history); showDetailView(detailView);
}

async function selectPortfolio(id) {
  if (Number(id) !== selectedId) {
    closeUpload();
    selectedSetPaths.clear();
    selectedPortfolio = null;
    document.querySelector('#manual-history-controls').hidden = Number(id) !== historyPortfolioId;
  }
  selectedId=Number(id); renderList();
  const portfolioId = selectedId;
  showDetailStatus('Cargando detalle y tablas del portafolio…',true);
  try {
    const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios/${selectedId}?scope=full_history`,{cache:'no-store'});
    const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
    if (portfolioId === selectedId) renderDetail(data.portfolio);
  } catch(error) {
    if (portfolioId !== selectedId) return;
    showDetailStatus(`No se pudo cargar el portafolio: ${error.message}`);
    toast(error.message,true);
  }
}

async function refreshPortfolioResults(portfolioId = selectedId) {
  const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios/${portfolioId}?scope=full_history`,{cache:'no-store'});
  const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
  if (Number(portfolioId) === selectedId) renderDetail(data.portfolio);
}

function closeUpload() {
  pendingUpload = null;
  uploadForm.hidden = true;
  document.querySelector('#manual-set-files').value = '';
  uploadList.replaceChildren();
}

function renderUpload() {
  const {drafts, experts} = pendingUpload;
  uploadList.innerHTML = drafts.map((draft, index) => ManualSetDrafts.fieldsMarkup(draft, index, experts, false)).join('');
  uploadForm.hidden = false;
}

async function prepareUpload(files) {
  const chosen = Array.from(files || []).filter(file => /\.set$/i.test(file.name));
  if (!selectedId || !chosen.length) return;
  const request = {portfolioId: selectedId};
  pendingUpload = request;
  uploadForm.hidden = true;
  try {
    const [drafts, defaults] = await Promise.all([
      Promise.all(chosen.map(ManualSetDrafts.readDraft)),
      ManualSetDrafts.loadDefaults(nodeId).catch(error => {
        toast(`No se pudo consultar Market: ${error.message}`, true);
        return {};
      }),
    ]);
    if (pendingUpload !== request) return;
    Object.assign(request, {drafts, experts: defaults.market_experts || []});
    renderUpload();
  } catch (error) {
    if (pendingUpload === request) closeUpload();
    toast(error.message, true);
  }
}

async function postNode(action, payload) {
  const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/${action}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scope:'full_history',...payload})});
  const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
  return data;
}

async function postMembers(payload) {
  const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-members`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scope:'full_history',...payload})});
  return {response,data:await response.json()};
}

// El manager contesta 409 cuando la cartera está operando en real: no es un
// rechazo, es la pregunta. Se enseña lo que queda descuadrado —el aviso ya
// viene redactado y con los usos nombrados— y, si el usuario sigue, se repite
// la misma petición confirmada. Devuelve null si dijo que no.
async function changeMembers(request,question,confirmedWarnings = new Set()) {
  let {response,data}=await postMembers(request);
  if(response.status===409&&data.needs_live_trading_ack) {
    if (!confirmedWarnings.has(data.error)) {
      if(!confirm(`${data.error}\n\n${question}`)) return null;
      confirmedWarnings.add(data.error);
    }
    ({response,data}=await postMembers({...request,live_trading_ack:true}));
  }
  if(!response.ok) throw new Error(data.error||response.statusText);
  return data;
}

async function saveMemberAuditStart(member, input) {
  if (!input.reportValidity() || memberChangeRunning) return;
  const portfolioId = selectedPortfolio.id;
  memberChangeRunning = true;
  syncMemberSelection();
  try {
    const result = await postNode('manual-members', {
      operation: 'set-audit-start', portfolio_id: portfolioId,
      set_path: member.set_path, audit_started_on: input.value,
    });
    member.audit_started_on = result.audit_started_on;
    input.defaultValue = member.audit_started_on;
    toast(member.audit_started_on ? 'Inicio de uso guardado.' : 'Inicio de uso borrado.');
  } catch (error) {
    toast(error.message, true);
  } finally {
    memberChangeRunning = false;
    syncMemberSelection();
  }
}

async function uploadSets(event) {
  event.preventDefault();
  const request = pendingUpload;
  if (!request?.drafts) return;
  const {portfolioId, drafts} = request;
  const button=document.querySelector('#manual-upload-save'); button.disabled=true;
  try {
    if (drafts.reduce((sum, draft) => sum + draft.file.size, 0) > 35_000_000) throw new Error('Los sets superan el límite de 35 MB.');
    const uploaded=drafts.map(draft => ManualSetDrafts.uploadedSet(draft, false));
    const data=await changeMembers(
      {operation:'add',portfolio_id:portfolioId,files:uploaded},
      `¿Añadir ${drafts.length} set${drafts.length===1?'':'s'} de todas formas?`,
    );
    if(!data) return;
    if (pendingUpload === request) closeUpload();
    await loadInventory();
    toast(`${data.added} set${data.added===1?'':'s'} añadido${data.added===1?'':'s'}.${alreadyExcludedNote(data.already_excluded)} Genera el histórico OHLC antes de volver a marcar el portafolio como operando en real.`);
  } catch(error) { toast(error.message,true); }
  finally { button.disabled=false; }
}

async function applyMemberBatch(operation, members) {
  if (!members.length || memberChangeRunning || !selectedPortfolio) return;
  const portfolioId = selectedPortfolio.id;
  const remove = operation === 'remove';
  const verb = {remove:'Eliminar', exclude:'Excluir', reinstate:'Reintegrar'}[operation];
  const target = members.length === 1 ? members[0].set_name : `${members.length} sets`;
  if (remove && members.length >= selectedPortfolio.members.length) {
    toast('El portafolio debe conservar al menos un set. Para borrarlo entero, usa Borrar portafolio.', true);
    return;
  }
  if (remove && !confirm(`Se eliminará del portafolio y del disco del agente: ${target}. ¿Continuar?`)) return;
  memberChangeRunning = true;
  syncMemberSelection();
  try {
    if (!remove) {
      const strategies = await sharedStrategies(postNode, members.map(member => member.set_path), portfolioId);
      if (!(await confirmSharedStrategies(strategies, {exclude: operation === 'exclude'}))) return;
    }
    const {results, warnings} = await submitMemberBatch(operation, portfolioId, members, `¿${verb} ${target} de todas formas?`);
    if (results.length) {
      if (remove) await loadInventory();
      else if (Number(portfolioId) === selectedId) await refreshPortfolioResults(portfolioId);
    }
    if (!results.length && !warnings.length) return;
    const label = {remove:'Eliminados', exclude:'Excluidos de auditoría', reinstate:'Reintegrados'}[operation];
    toast(`${label}: ${results.length}/${members.length}. ${warnings.join(' ')}` +
      sharedOutcomeNote(results, operation === 'exclude'), warnings.length > 0);
  } catch (error) {
    toast(error.message, true);
  } finally {
    memberChangeRunning = false;
    syncMemberSelection();
  }
}

async function submitMemberBatch(operation, portfolioId, members, question) {
  const results = [];
  const warnings = [];
  const confirmedWarnings = new Set();
  for (const {set_path: setPath, set_name: setName} of members) {
    try {
      const result = await changeMembers({operation, portfolio_id: portfolioId, set_path: setPath}, question, confirmedWarnings);
      if (!result) break;
      results.push(result);
      if (result.file_removed === false) warnings.push(`${setName}: el agente no pudo retirar el fichero.`);
    } catch (error) {
      warnings.push(`${setName}: ${error.message}`);
      break;
    }
  }
  return {results, warnings};
}

async function loadInventory() {
  if(!nodeId){inventory.textContent='Falta seleccionar el nodo.';return;}
  try {
    const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolios?scope=full_history`,{cache:'no-store'});
    const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
    portfolios=(data.portfolios||[]).filter(row=>row.manual_portfolio);
    document.querySelector('#manual-inventory-title').textContent=data.node?.name||nodeId;
    const portfolioId = portfolios.some(row => Number(row.id) === selectedId) ? selectedId : Number(portfolios[0]?.id || 0);
    renderSummary();
    if (portfolioId) await selectPortfolio(portfolioId);
    else {
      selectedId = 0;
      selectedPortfolio = null;
      selectedSetPaths.clear();
      document.querySelector('#manual-history-controls').hidden = true;
      renderList();
      showDetailStatus('Selecciona un portafolio.');
    }
  } catch(error) { inventory.textContent=error.message; toast(error.message,true); }
}

async function showHistoryControls() {
  const controls=document.querySelector('#manual-history-controls'); const button=document.querySelector('#manual-history-button');
  if (historyPortfolioId && historyPortfolioId !== selectedId) {
    toast(`El histórico del portafolio #${historyPortfolioId} sigue en curso.`);
    return;
  }
  controls.hidden=false; controls.scrollIntoView({behavior:'smooth',block:'nearest'});
  if (historyPortfolioId) return;
  const portfolioId = selectedId;
  const start = document.querySelector('#manual-history-start');
  start.disabled = true;
  button.disabled=true; button.textContent='Consultando el nodo…'; paintProgress('loading');
  try {
    const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-defaults`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scope:'full_history'})});
    const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
    if (portfolioId !== selectedId) return;
    historySupportsSelection = data.supports_history_set_selection === true;
    document.querySelector('#manual-from-date').value=data.from_date||''; document.querySelector('#manual-to-date').value=data.to_date||'';
    start.disabled = false;
    paintProgress('ready');
  } catch (error) {
    if (portfolioId === selectedId) paintProgress('failed', [error.message]);
    throw error;
  } finally { button.disabled=false; button.textContent='Configurar histórico OHLC'; }
}

function historyProgress(progress={}) {
  const completed=Number(progress.jobs_completed||0); const active=Number(progress.active_jobs||0);
  const remaining=progress.remaining_queue==null?null:Number(progress.remaining_queue); const total=completed+active+Number(remaining||0);
  const detail=[]; if(total>0) detail.push(`${completed}/${total} completados`);
  if(active>0) detail.push(`${active} en ejecución`); if(remaining!=null) detail.push(`${remaining} en cola`);
  return {percent:total>0?Math.min(99,Math.round(completed*100/total)):35,detail:detail.join(' · ')};
}

function paintProgress(state,lines=[],progress={}) {
  const values={loading:12,ready:0,starting:5,queued:8,running:35,completed:100,failed:100,interrupted:100};
  const labels={loading:'Consultando configuración',ready:'Preparado para iniciar',starting:'Enviando trabajo al nodo',queued:'Histórico en cola',running:'Generando histórico OHLC',completed:'Histórico terminado',failed:'El histórico ha fallado',interrupted:'Histórico interrumpido'};
  const observed=historyProgress(progress); const percent=state==='running'?observed.percent:(values[state]??8);
  const fallback={loading:'Leyendo fechas del nodo…',ready:'Revisa las fechas y pulsa Iniciar histórico OHLC.',starting:'El nodo está recibiendo la solicitud…',queued:'Esperando turno en el nodo…'};
  document.querySelector('#manual-progress-label').textContent=labels[state]||'Preparando';
  document.querySelector('#manual-progress-percent').textContent=state==='running'&&!(progress.jobs_started||progress.jobs_completed)?'En curso':`${percent}%`;
  document.querySelector('#manual-progress').style.width=`${percent}%`;
  document.querySelector('#manual-progress-track').classList.toggle('indeterminate',['loading','starting'].includes(state)||(state==='running'&&!progress.jobs_started));
  document.querySelector('#manual-progress-detail').textContent=observed.detail||lines.slice(-2).join(' · ')||fallback[state]||'Esperando información del nodo…';
}

function isCurrentHistory(job) {
  if(job.job_type!=='manual_history'||Number((job.request||{}).portfolio_id)!==historyPortfolioId) return false;
  if(historyJobId) return job.job_id===historyJobId;
  if (historySupportsSelection && historyQueueId) {
    return job.queue_item_id === historyQueueId || job.job_id === historyQueueId;
  }
  const started=Date.parse(job.started_at||'');
  return Number.isFinite(started)&&started>=historyRequestedAt-60000;
}

function queuedHistoryDetail(node) {
  const queue=node.task_queue||{}; const items=queue.items||[];
  const item=items.find(row=>row.id===historyQueueId);
  return item?`Posición ${item.position} de ${queue.count} en la cola del nodo.`:'Esperando que el nodo publique el trabajo nuevo…';
}

async function pollHistory() {
  const requestedAt = historyRequestedAt;
  const [statusResponse,logResponse]=await Promise.all([fetch('/api/nodes',{cache:'no-store'}),fetch(`/api/nodes/${encodeURIComponent(nodeId)}/logs?lines=100`,{cache:'no-store'})]);
  const status=await statusResponse.json(); const logs=await logResponse.json(); const node=(status.nodes||[]).find(item=>(item.manager_node?.id||item.node?.id)===nodeId)||{}; const job=node.job||{};
  if (!historyPortfolioId || historyRequestedAt !== requestedAt) return;
  if(!statusResponse.ok||!logResponse.ok) throw new Error('No se pudo consultar el avance del nodo.');
  const matches=!node.stale&&isCurrentHistory(job);
  if(!matches){paintProgress('queued',[queuedHistoryDetail(node)]);return;}
  const state=job.status||'running'; paintProgress(state,job.error ? [job.error] : logs.lines||[],node.live_progress||{});
  if(['completed','failed','interrupted'].includes(state)){
    const portfolioId = historyPortfolioId;
    historyPortfolioId = 0;
    submittedHistoryTarget = '';
    clearInterval(historyTimer); historyTimer=null; document.querySelector('#manual-history-start').disabled=false;
    syncMemberSelection();
    if (portfolioId === selectedId) refreshPortfolioResults().catch(error=>toast(error.message,true));
  }
}

async function startHistory() {
  if (!selectedPortfolio || historyPortfolioId) return;
  const paths = selectedMembers().map(member => member.set_path);
  historyPortfolioId = selectedId;
  submittedHistoryTarget = historyTarget(paths.length);
  syncMemberSelection();
  const button=document.querySelector('#manual-history-start'); historyJobId=''; historyQueueId=''; historyRequestedAt=Date.now();
  button.disabled=true; paintProgress('starting');
  try {
    const data = await postNode('manual-history', {
      portfolio_id: historyPortfolioId,
      from_date: document.querySelector('#manual-from-date').value.trim(),
      to_date: document.querySelector('#manual-to-date').value.trim(),
      use_multiterminal:ManualSetDrafts.useMultiterminal(),
      ...(paths.length ? {set_paths: paths} : {}),
    });
    if(data.queued) historyQueueId=String((data.queue_item||{}).id||'');
    else historyJobId=String(data.job_id||'');
    paintProgress(data.queued?'queued':'running'); clearInterval(historyTimer);
    historyTimer=setInterval(()=>pollHistory().catch(error=>paintProgress('running',[error.message])),1500);
    pollHistory().catch(error=>paintProgress('running',[error.message]));
  } catch(error) {
    historyPortfolioId = 0;
    submittedHistoryTarget = '';
    button.disabled=false;
    syncMemberSelection();
    paintProgress('failed',[error.message]);
    toast(error.message,true);
  }
}

async function readTask() {
  const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/task?scope=full_history`,{cache:'no-store'});
  const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
  return data.task||{};
}

// El borrado es la misma tarea en cola que la de Portafolio UBS, asi que puede
// esperar a que termine el calculo del nodo: se sigue por su `progress` hasta
// que la cola la cierra.
async function waitForDeletion(portfolioId, taskId) {
  for(let attempt=0;attempt<600;attempt+=1) {
    await new Promise(resolve=>setTimeout(resolve,1000));
    const task=await readTask();
    if(String(task.id||'')!==taskId) continue;
    showDetailStatus(task.progress||`Borrando el portafolio #${portfolioId}…`,true);
    if(task.status==='completed') return;
    if(task.status==='failed') throw new Error(task.error||'El nodo no pudo borrar el portafolio.');
  }
  throw new Error('El nodo no confirmó el borrado; vuelve a cargar la pantalla.');
}

async function deletePortfolio() {
  const portfolioId=selectedId;
  if(!portfolioId||!confirm(`Se borrará el portafolio manual #${portfolioId} y dejará de estar disponible para auditorías. ¿Continuar?`)) return;
  const button=document.querySelector('#manual-delete'); button.disabled=true;
  try {
    const response=await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/delete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scope:'full_history',portfolio_id:portfolioId})});
    const data=await response.json(); if(!response.ok) throw new Error(data.error||response.statusText);
    showDetailStatus(`Borrado del portafolio #${portfolioId} añadido a tareas pendientes…`,true);
    await waitForDeletion(portfolioId,String((data.task||{}).id||''));
    if (portfolioId === historyPortfolioId) {
      historyPortfolioId = 0; submittedHistoryTarget = '';
      clearInterval(historyTimer); historyTimer=null;
      document.querySelector('#manual-history-start').disabled=false;
    }
    await loadInventory();
    if(!selectedId) showDetailStatus('Selecciona un portafolio.');
    toast(`Portafolio #${portfolioId} borrado.`);
  } catch(error) {
    showDetailStatus(`No se pudo borrar el portafolio: ${error.message}`);
    toast(error.message,true);
  } finally { button.disabled=false; }
}

inventory.addEventListener('click',event=>{const item=event.target.closest('[data-id]');if(item)selectPortfolio(item.dataset.id);});
document.querySelector('#manual-delete').addEventListener('click',deletePortfolio);
document.querySelector('#manual-add-sets').addEventListener('click',()=>document.querySelector('#manual-set-files').click());
document.querySelector('#manual-set-files').addEventListener('change',event=>prepareUpload(event.target.files));
document.querySelector('#manual-upload-cancel').addEventListener('click',closeUpload);
uploadForm.addEventListener('submit',uploadSets);
uploadList.addEventListener('input',event=>{
  if (pendingUpload?.drafts && ManualSetDrafts.updateDraft(pendingUpload.drafts, event.target)) {
    const index = event.target.dataset.setIndex;
    renderUpload();
    uploadList.querySelector(`[data-set-index="${index}"][data-set-field="expert"]`)?.focus();
  }
});
document.querySelector('#manual-members').addEventListener('click', event => {
  const button = event.target.closest('button[data-set-path]');
  if (!button || button.disabled || !selectedPortfolio) return;
  const member = selectableMembers().find(item => item.set_path === button.dataset.setPath);
  if (!member) return;
  if (button.hasAttribute('data-save-audit-start')) saveMemberAuditStart(member, button.parentElement.querySelector('input'));
  else applyMemberBatch(button.dataset.auditOperation || 'remove', [member]);
});
document.querySelector('#manual-members').addEventListener('input', event => {
  if (event.target.matches('[data-audit-start]')) syncMemberSelection();
});
document.querySelector('#manual-members').addEventListener('change', event => {
  const input = event.target.closest('input[data-set-path]');
  if (!input) return;
  if (input.checked) selectedSetPaths.add(input.dataset.setPath);
  else selectedSetPaths.delete(input.dataset.setPath);
  syncMemberSelection();
});
document.querySelector('#manual-select-all').addEventListener('change', event => {
  selectedSetPaths.clear();
  if (event.target.checked) {
    for (const member of selectableMembers()) selectedSetPaths.add(member.set_path);
  }
  syncMemberSelection();
});
for (const operation of ['remove', 'exclude', 'reinstate']) {
  document.querySelector(`#manual-${operation}-selected`).addEventListener('click', () => {
    applyMemberBatch(operation, selectedMembers(operation === 'remove' ? undefined : operation));
  });
}
document.querySelector('#manual-history-button').addEventListener('click',()=>showHistoryControls().catch(error=>toast(error.message,true)));
document.querySelector('#manual-history-start').addEventListener('click',startHistory);
document.querySelector('#manual-strategy-tab').addEventListener('click',()=>showDetailView('strategy'));
document.querySelector('#manual-portfolio-tab').addEventListener('click',()=>showDetailView('portfolio'));
document.querySelector('#manual-create-link').href=`/portfolio_manual.html?node=${encodeURIComponent(nodeId)}`;
loadInventory();
