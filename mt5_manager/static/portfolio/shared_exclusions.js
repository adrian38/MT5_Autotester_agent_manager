/* Resumen de excluidas compartidas: qué estrategia cayó, cuándo, desde qué
 * portafolio y en cuáles está. «Portafolios activos» son los marcados operando
 * en real, el mismo criterio que la pantalla desde la que se llega aquí. */
const SCOPE_PAGES = {
  full_history: {kind: 'UBS', page: '/portfolios.html'},
  monthly: {kind: 'UBS mensual', page: '/portfolios_monthly.html'},
};
let nodes = [];
let filter = new URLSearchParams(location.search).get('filtro') === 'activos' ? 'live' : 'all';

const isLive = strategy => strategy.portfolios.some(copy => copy.live);
const isPending = strategy => strategy.portfolios.some(copy => !copy.excluded_since);
const visibleStrategies = node => (node.strategies || []).filter(item => filter === 'all' || isLive(item));

// El alias prestado dice de quién es: el portafolio no lo tiene puesto.
function aliasMarkup(note) {
  return note.family_alias
    ? `<span class="family-alias">· ${reasonEsc(note.family_alias)} <small>(alias del #${note.family_alias_from})</small></span>` : '';
}

const detailMarkup = note => note.detail ? `<small class="copy-detail">${reasonEsc(note.detail)}</small>` : '';

function copyMarkup(nodeId, copy) {
  const scope = SCOPE_PAGES[copy.scope] || SCOPE_PAGES.full_history;
  const node = encodeURIComponent(nodeId);
  const url = copy.manual
    ? `/manual_portfolios.html?node=${node}&portfolio=${copy.portfolio_id}`
    : `${scope.page}?node=${node}`;
  const live = copy.live ? '<b class="copy-live">Activo</b>' : '';
  const pending = copy.excluded_since ? '' : '<b class="copy-pending">Sin excluir</b>';
  return `<li><a href="${url}">${reasonEsc(copy.label)}</a>${aliasMarkup(copy)}<small>${copy.manual ? 'Manual' : scope.kind}</small>${live}${pending}${detailMarkup(copy)}</li>`;
}

function strategyMarkup(nodeId, strategy) {
  const market = [strategy.symbol, strategy.timeframe].filter(Boolean).join(' ');
  const date = strategy.excluded_since.split('-').reverse().join('/');
  const reason = strategy.reason_code ? `<small>${reasonEsc(exclusionReasonLabel(strategy.reason_code))}</small>` : '';
  // Los activos primero: son los que cambian lo que se audita.
  const copies = [...strategy.portfolios].sort((a, b) => Number(b.live) - Number(a.live) || b.portfolio_id - a.portfolio_id);
  return `<tr>
    <td><strong title="${reasonEsc(strategy.set_name)}">${reasonEsc(shortSetName(strategy.set_name))}</strong><small>${reasonEsc(market)}</small></td>
    <td>${reasonEsc(date)}${reason}</td>
    <td>${reasonEsc(strategy.source_portfolio) || '<span class="unknown-origin">No se guardó</span>'} ${aliasMarkup(strategy.source_note)}${detailMarkup(strategy.source_note)}</td>
    <td><ul class="exclusion-copies">${copies.map(copy => copyMarkup(nodeId, copy)).join('')}</ul></td>
  </tr>`;
}

function loadingMarkup(text) {
  return `<div class="exclusion-loading"><span class="save-spinner" aria-hidden="true"></span><p>${reasonEsc(text)}</p></div>`;
}

function brokerMarkup(node) {
  if (!node.strategies) {
    return `<section class="exclusion-broker"><h2>${reasonEsc(node.name)}</h2>${loadingMarkup('Leyendo sus portafolios…')}</section>`;
  }
  const rows = visibleStrategies(node);
  const empty = node.error ? `No se pudo leer: ${node.error}`
    : filter === 'live' ? 'Ninguna excluida compartida en sus portafolios activos.'
      : 'Ninguna excluida está en más de un portafolio.';
  const body = rows.length
    ? `<div class="universe-table-wrap"><table class="universe-table exclusion-table">
        <thead><tr><th>Estrategia</th><th>Excluida</th><th>Desde</th><th>Portafolios que la tienen</th></tr></thead>
        <tbody>${rows.map(row => strategyMarkup(node.id, row)).join('')}</tbody></table></div>`
    : `<p class="exclusion-empty${node.error ? ' failed' : ''}">${reasonEsc(empty)}</p>`;
  return `<section class="exclusion-broker"><h2>${reasonEsc(node.name)} <span>${node.error ? '' : rows.length}</span></h2>${body}</section>`;
}

function render() {
  const all = nodes.flatMap(node => node.strategies || []);
  // Con un bróker por llegar el recuento sería un cero falso.
  const waiting = nodes.some(node => !node.strategies);
  const counts = {all: all.length, live: all.filter(isLive).length};
  document.querySelectorAll('[data-filter]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.filter === filter));
    button.querySelector('span').textContent = waiting ? '…' : counts[button.dataset.filter];
  });
  const pending = nodes.flatMap(visibleStrategies).filter(isPending).length;
  document.querySelector('#exclusion-totals').textContent = pending
    ? `${pending} ${pending === 1 ? 'sigue' : 'siguen'} sin excluir en algún portafolio.` : '';
  document.querySelector('#exclusion-brokers').innerHTML = nodes.map(brokerMarkup).join('');
}

async function read(url) {
  const response = await fetch(url, {cache: 'no-store'});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function loadBroker(node) {
  try {
    Object.assign(node, await read(`/api/shared-exclusions?node=${encodeURIComponent(node.id)}`));
  } catch (error) {
    Object.assign(node, {strategies: [], error: error.message});
  }
  render();
}

async function load() {
  const state = document.querySelector('#refresh-state');
  const button = document.querySelector('#refresh');
  state.textContent = 'Cargando…';
  button.disabled = true;
  try {
    nodes = (await read('/api/shared-exclusions')).nodes;
    render();
    await Promise.all(nodes.map(loadBroker));
    state.textContent = `Actualizado ${new Date().toLocaleTimeString('es-ES')}`;
  } catch (error) {
    state.textContent = 'No se pudo cargar';
    nodes = [];
    document.querySelector('#exclusion-brokers').innerHTML = `<div class="exclusion-loading failed"><p>${reasonEsc(`No se pudo cargar: ${error.message}`)}</p></div>`;
  } finally {
    button.disabled = false;
  }
}

document.querySelectorAll('[data-filter]').forEach(button => button.addEventListener('click', () => {
  filter = button.dataset.filter;
  // En la URL, para que recargar o guardar el enlace conserve el filtro.
  history.replaceState(null, '', filter === 'live' ? '?filtro=activos' : location.pathname);
  render();
}));
document.querySelector('#refresh').addEventListener('click', load);
load();
