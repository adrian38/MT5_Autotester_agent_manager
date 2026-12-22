/* Probador: las estrategias apartadas con «Probar» en el detalle UBS, una tabla
 * por portafolio (por su alias) dentro de cada bróker. Exportar descarga su
 * `.set` con el nombre de la estrategia en `EA_Comment`; eso lo hace el
 * servidor (`portfolio_tester.with_strategy_comment`), no la pantalla. */
let nodes = [];
const brokers = document.querySelector('#tester-brokers');
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'})[char]);
const lot = value => Number(value || 0).toLocaleString('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2});

function toast(message, error = false) {
  const element = document.querySelector('#toast');
  element.textContent = message;
  element.className = error ? 'show error' : 'show';
  setTimeout(() => { element.className = ''; }, 4500);
}

// El alias es como el usuario conoce el portafolio; sin él, su número.
const portfolioTitle = item => item.portfolio_alias
  ? `${esc(item.portfolio_alias)} <span>#${item.portfolio_id}</span>`
  : `#${item.portfolio_id} <span>${esc(item.portfolio_name)}</span>`;

function byPortfolio(items) {
  const groups = new Map();
  for (const item of items) {
    if (!groups.has(item.portfolio_id)) groups.set(item.portfolio_id, []);
    groups.get(item.portfolio_id).push(item);
  }
  return [...groups.values()].sort((a, b) => b[0].portfolio_id - a[0].portfolio_id);
}

function rowMarkup(node, item) {
  const added = String(item.added_at || '').slice(0, 10).split('-').reverse().join('/');
  return `<tr>
    <td title="${esc(item.set_path)}">${esc(item.set_name)}</td>
    <td><strong>${esc(item.symbol)}</strong></td><td>${esc(item.timeframe)}</td>
    <td>${esc(item.variant || '—')}</td><td>${lot(item.lot)}</td>
    <td>${esc(item.candidate_id || '—')}</td><td>${esc(added)}</td>
    <td><div class="table-actions">
      <button type="button" class="table-action" onclick="exportStrategy('${esc(node.id)}','${esc(item.id)}')">Exportar .set</button>
      <button type="button" class="secondary table-action" onclick="removeStrategy('${esc(node.id)}','${esc(item.id)}')">Quitar</button>
    </div></td>
  </tr>`;
}

function portfolioMarkup(node, items) {
  return `<section class="tester-portfolio"><h3>${portfolioTitle(items[0])}</h3>
    <div class="universe-table-wrap"><table class="universe-table tester-table">
      <thead><tr><th>Estrategia</th><th>Símbolo</th><th>TF</th><th>Variante</th><th>Lote</th><th>Cuenta / candidato</th><th>Añadida</th><th>Acciones</th></tr></thead>
      <tbody>${items.map(item => rowMarkup(node, item)).join('')}</tbody>
    </table></div></section>`;
}

function render() {
  const filled = nodes.filter(node => (node.items || []).length);
  brokers.innerHTML = filled.length
    ? filled.map(node => `<section class="tester-broker"><h2>${esc(node.name)} <span>${node.items.length}</span></h2>
        ${byPortfolio(node.items).map(items => portfolioMarkup(node, items)).join('')}</section>`).join('')
    : '<p class="tester-empty">Todavía no hay estrategias en el probador. Añádelas con «Probar» en el detalle de un portafolio UBS.</p>';
}

async function load() {
  const state = document.querySelector('#refresh-state');
  state.textContent = 'Cargando…';
  try {
    const response = await fetch('/api/tester', {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    nodes = data.nodes || [];
    render();
    state.textContent = `Actualizado ${new Date().toLocaleTimeString('es-ES')}`;
  } catch (error) {
    brokers.innerHTML = `<div class="tester-loading failed"><p>${esc(error.message)}</p></div>`;
    state.textContent = 'Error';
  }
}

async function exportStrategy(nodeId, id) {
  try {
    const response = await fetch(`/api/tester/export?node=${encodeURIComponent(nodeId)}&id=${encodeURIComponent(id)}`, {cache: 'no-store'});
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || response.statusText);
    }
    const disposition = response.headers.get('Content-Disposition') || '';
    const name = (disposition.match(/filename="([^"]+)"/) || [])[1] || 'estrategia.set';
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    toast(`Exportado ${name}.`);
  } catch (error) { toast(error.message, true); }
}

async function removeStrategy(nodeId, id) {
  const item = (nodes.find(node => node.id === nodeId)?.items || []).find(row => row.id === id);
  if (!item || !confirm(`¿Quitar ${item.set_name} del probador?`)) return;
  try {
    const response = await fetch('/api/tester/remove', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({node: nodeId, id}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    await load();
  } catch (error) { toast(error.message, true); }
}

window.exportStrategy = exportStrategy;
window.removeStrategy = removeStrategy;
document.querySelector('#refresh').addEventListener('click', load);
load();
