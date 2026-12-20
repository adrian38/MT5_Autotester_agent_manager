(() => {
  const byId = id => document.getElementById(id);
  const select = byId('wallet');
  const fields = byId('wallet-fields');
  const name = byId('wallet-name');
  const account = byId('wallet-account');
  const picker = byId('wallet-portfolio');
  const add = byId('wallet-add');
  const remainder = byId('wallet-remainder');
  const error = byId('wallet-error');
  const dialog = byId('wallet-dialog');
  const configure = byId('wallet-configure');
  const create = byId('wallet-new');
  const summary = byId('wallet-summary');
  const summaryStatus = byId('wallet-summary-status');
  const strategyStatus = byId('wallet-strategies-status');
  const strategyPortfolios = byId('wallet-strategy-portfolios');
  const strategyTemplate = byId('wallet-strategy-portfolio');
  const tabs = [...byId('wallet-tabs').querySelectorAll('[role="tab"]')];
  const refresh = byId('refresh');
  const refreshState = byId('refresh-state');
  const path = '/api/carteras/definiciones';
  const amount = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const strategyLot = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 8});
  const strategyTime = new Intl.DateTimeFormat('es-ES', {dateStyle: 'short', timeStyle: 'short'});
  let definitions = new Map();
  let accounts = new Map();
  let nodes = [];
  let memberRows = [];
  let available = [];
  let auditAccounts = {};
  let editingId = '';
  let activeTab = byId('wallet-general-tab');
  let walletRequest = 0;
  let portfolioRequest = 0;
  let curveKey = 'wallet';
  const brokers = new Map();

  async function request(url, options = {}) {
    const response = await fetch(url, {cache: 'no-store', ...options});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
    return data;
  }

  function showWalletOptions(selected = '') {
    const options = Array.from(definitions.values(), row => new Option(row.name, row.id));
    select.replaceChildren(...(options.length ? options : [new Option('Sin carteras', '')]));
    if (definitions.has(selected)) select.value = selected;
    select.disabled = !options.length;
    configure.disabled = !options.length;
  }

  function showStart() {
    const dates = memberRows.map(row => row.added_on || row.created_on);
    const start = dates.length && dates.every(Boolean) ? dates.sort()[0] : '';
    byId('wallet-start').textContent = start ? 'Inicio de la cartera: ' + start : '';
  }

  function portfolioLabel(row) {
    const logins = [...new Set(auditedAccounts(row).map(key => accounts.get(key)?.login).filter(Boolean))];
    return [row.name || '#' + row.portfolio_id, logins.join(', '), brokers.get(row.node_id)].filter(Boolean).join(' · ');
  }

  function auditedAccounts(row) {
    return auditAccounts[[row.node_id, row.scope, row.portfolio_id].join('/')] || [];
  }

  function copyCommentField(row, title) {
    const sources = auditedAccounts(row);
    const differentAccount = Boolean(account.value && sources.length && !sources.includes(account.value));
    const required = differentAccount || (!row.receives_remainder && memberRows.some(member => member.receives_remainder));
    if (!required && sources.includes(account.value) && !row.copy_comment) return null;
    const label = document.createElement('label');
    label.className = 'wallet-comment';
    label.textContent = required ? 'Comentario de copia' : 'Comentario de copia (opcional)';
    const input = document.createElement('input');
    input.type = 'text';
    input.maxLength = 250;
    input.required = required;
    input.value = row.copy_comment || '';
    input.setAttribute('aria-label', label.textContent + ' de ' + title);
    input.addEventListener('input', () => { row.copy_comment = input.value; });
    label.append(input);
    if (differentAccount) {
      const hint = document.createElement('small');
      const sourcesText = sources.map(key => {
        const source = accounts.get(key);
        return source ? source.login + ' · ' + source.server : key;
      }).join(', ');
      hint.textContent = 'La auditoría usa otra cuenta (' + sourcesText + '). Introduce el comentario de apertura en esta cuenta.';
      label.append(hint);
    }
    return label;
  }

  function memberItem(row) {
    const item = document.createElement('li');
    const title = document.createElement('strong');
    title.textContent = portfolioLabel(row);
    const label = document.createElement('label');
    label.textContent = row.created_on ? 'Incorporación (si se omite: ' + row.created_on + ')' : 'Incorporación';
    const date = document.createElement('input');
    date.type = 'date';
    date.value = row.added_on || '';
    date.required = !row.created_on;
    date.setAttribute('aria-label', label.textContent + ' de ' + title.textContent);
    date.addEventListener('input', () => { row.added_on = date.value; showStart(); });
    label.append(date);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'secondary';
    remove.textContent = 'Quitar';
    remove.setAttribute('aria-label', 'Quitar ' + title.textContent);
    remove.addEventListener('click', () => { memberRows = memberRows.filter(member => member !== row); renderMembers(); });
    item.append(title, label, remove);
    const comment = copyCommentField(row, title.textContent);
    if (comment) item.append(comment);
    return item;
  }

  function renderMembers() {
    byId('wallet-members').replaceChildren(...memberRows.map(memberItem));
    remainder.replaceChildren(new Option('Usar la atribución de auditoría', ''),
      ...memberRows.map((row, index) => new Option(portfolioLabel(row), String(index))));
    const selected = memberRows.findIndex(row => row.receives_remainder);
    remainder.value = selected < 0 ? '' : String(selected);
    byId('wallet-remainder-field').hidden = !memberRows.length;
    showStart();
  }

  function openWallet(wallet) {
    editingId = wallet?.id || '';
    byId('wallet-dialog-title').textContent = wallet ? 'Configuración de la cartera' : 'Nueva cartera';
    name.value = wallet?.name || '';
    account.value = wallet?.account || '';
    memberRows = (wallet?.portfolios || []).map(row => ({...row}));
    error.textContent = wallet && !account.value ? 'La cuenta guardada ya no está disponible.' : '';
    fields.disabled = false;
    renderMembers();
    dialog.showModal();
    Array.from(dialog.querySelectorAll('.wallet-comment input:required'))
      .find(input => !input.value)?.focus();
    loadPortfolios(nodes);
  }

  function money(value, currency) {
    return amount.format(value) + (currency ? ' ' + currency : '');
  }

  function renderSummary(data) {
    const available = Boolean(data.source) && !data.pending_comments;
    byId('wallet-net').textContent = available ? money(data.net, data.currency) : '—';
    const source = {
      snapshot: 'Operaciones cerradas del sondeo de la cuenta',
      audit: 'Operaciones cerradas que constan en auditorías archivadas',
    }[data.source];
    const calculated = data.calculated_at
      ? ' · Calculado: ' + new Date(data.calculated_at).toLocaleString('es-ES', {dateStyle: 'short', timeStyle: 'short'})
      : '';
    byId('wallet-source').textContent = data.pending_comments ? ''
      : (source || 'La cuenta aún no tiene operaciones disponibles.') + calculated;
    summaryStatus.textContent = data.pending_comments ? 'Cálculo pendiente. Completa los comentarios de copia en Configuración.' : '';
    const curves = available ? data.curves : null;
    const wallet = curves?.wallet;
    byId('wallet-drawdown').textContent = wallet ? loss(wallet.drawdown, data.currency) : '—';
    byId('wallet-current-drawdown').textContent = wallet ? loss(wallet.current_drawdown, data.currency) : '—';
    const deepest = wallet?.valleys?.[0];
    byId('wallet-drawdown-note').textContent = deepest
      ? 'Fondo el ' + day(deepest.trough_at) + (deepest.recovered_at ? ' · recuperado el ' + day(deepest.recovered_at) : ' · sin recuperar')
      : '';
    byId('wallet-contributions').replaceChildren(...data.portfolios.map(row => {
      const line = document.createElement('tr');
      const title = document.createElement('th');
      title.scope = 'row';
      title.textContent = portfolioLabel(row);
      const cells = [row.net, row.drawdown, row.current_drawdown].map((value, index) => {
        const cell = document.createElement('td');
        if (row.missing_comment) cell.textContent = index ? '' : 'Falta el comentario de copia';
        else if (!available) cell.textContent = '—';
        else cell.textContent = index ? loss(value, data.currency) : money(value, data.currency);
        if (available && index && value) cell.className = 'worse';
        return cell;
      });
      line.append(title, ...cells);
      return line;
    }));
    renderValleyComparison(data, curves);
    renderCurves(data, curves);
    summary.hidden = false;
  }

  function loss(value, currency) {
    return value ? '−' + money(value, currency) : money(0, currency);
  }

  function day(value) {
    return value ? new Date(value).toLocaleDateString('es-ES') : '';
  }

  // Las tres curvas: la cartera y cada portafolio con lo que cuenta en ella.
  function curveEntries(data, curves) {
    return [
      {key: 'wallet', label: 'Cartera', curve: curves.wallet},
      ...data.portfolios.map(row => ({key: row.key, label: row.name || '#' + row.portfolio_id, curve: curves.portfolios[row.key]})),
    ].filter(entry => entry.curve);
  }

  function valleyCell(valley) {
    const cell = document.createElement('td');
    if (!valley) {
      cell.textContent = '—';
      return cell;
    }
    const depth = document.createElement('strong');
    depth.className = 'worse';
    depth.textContent = '−' + amount.format(valley.depth);
    const dates = document.createElement('small');
    dates.textContent = day(valley.started_at) + ' → ' + day(valley.trough_at)
      + (valley.recovered_at ? '' : ' · sin recuperar');
    cell.append(depth, dates);
    return cell;
  }

  function renderValleyComparison(data, curves) {
    const panel = byId('wallet-valleys-panel');
    panel.hidden = !curves;
    if (!curves) return;
    const entries = curveEntries(data, curves);
    const head = document.createElement('tr');
    for (const text of ['#', ...entries.map(entry => entry.label)]) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = text;
      head.append(cell);
    }
    byId('wallet-valley-head').replaceChildren(head);
    byId('wallet-valley-rows').replaceChildren(...[0, 1, 2, 3, 4].map(index => {
      const line = document.createElement('tr');
      const rank = document.createElement('th');
      rank.scope = 'row';
      rank.textContent = 'Valle ' + (index + 1);
      line.append(rank, ...entries.map(entry => valleyCell(entry.curve.valleys[index])));
      return line;
    }));
  }

  function showCurve(entries, currency) {
    const entry = entries.find(item => item.key === curveKey) || entries[0];
    curveKey = entry.key;
    byId('wallet-curve-title').textContent = entry.label;
    byId('wallet-curve-tabs').replaceChildren(...entries.map(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = item.label;
      button.className = item.key === entry.key ? '' : 'secondary';
      button.setAttribute('aria-pressed', String(item.key === entry.key));
      button.addEventListener('click', () => { curveKey = item.key; showCurve(entries, currency); });
      return button;
    }));
    PortfolioCurveView.renderCurve(byId('wallet-curve'), entry.curve.curve, {title: 'Beneficio acumulado de ' + entry.label});
    PortfolioCurveView.renderCurve(byId('wallet-underwater'), entry.curve.underwater,
      {underwater: true, title: 'Drawdown de ' + entry.label});
    const isWallet = entry.key === 'wallet';
    byId('wallet-valleys-title').textContent = isWallet ? 'Valles y culpables' : 'Valles';
    byId('wallet-valleys-note').textContent = isWallet
      ? 'Culpa: lo que aportó cada portafolio desde el máximo hasta el fondo, como parte de la caída (' + currency
        + '). Suman 100 %; una parte negativa es un portafolio que ganó mientras la cartera caía.'
      : 'Valles de este portafolio con sus propias operaciones dentro de la cartera.';
    PortfolioCurveView.mountValleys(byId('wallet-valleys'), entry.curve.valleys,
      {breakdown: isWallet ? 'portfolios' : 'none'});
  }

  function renderCurves(data, curves) {
    const panel = byId('wallet-curve-panel');
    panel.hidden = !curves;
    if (curves) showCurve(curveEntries(data, curves), data.currency);
  }

  async function loadSummary(current) {
    summary.hidden = true;
    if (!select.value) {
      summaryStatus.textContent = 'Crea una cartera para ver su resultado.';
      return;
    }
    summaryStatus.textContent = 'Cargando cartera…';
    try {
      const data = await request('/api/carteras/resumen?wallet=' + encodeURIComponent(select.value));
      if (current === walletRequest) renderSummary(data);
    } catch (failure) {
      if (current === walletRequest) summaryStatus.textContent = failure.message;
    }
  }

  function strategyRow(strategy) {
    const row = document.createElement('tr');
    const name = document.createElement('th');
    name.scope = 'row';
    name.textContent = strategy.name;
    row.append(name);
    const opened = new Date(strategy.opened_at);
    const values = [
      strategy.lot == null ? 'Sin lectura' : strategyLot.format(strategy.lot),
      strategy.symbol || '—',
      Number.isNaN(opened.getTime()) ? '—' : strategyTime.format(opened),
    ];
    for (const value of values) row.insertCell().textContent = value;
    return row;
  }

  function strategyPortfolio(portfolio) {
    const card = strategyTemplate.content.firstElementChild.cloneNode(true);
    const name = portfolio.name || '#' + portfolio.portfolio_id;
    const source = [portfolio.login, portfolio.server].filter(Boolean).join(' · ');
    card.querySelector('h2').textContent = name;
    const description = card.querySelector('.subtitle');
    description.textContent = source ? 'Cuenta auditada ' + source : 'Cuenta auditada sin identificar';
    const table = card.querySelector('table');
    table.setAttribute('aria-label', 'Estrategias de ' + name);
    if (!portfolio.strategies.length) {
      description.textContent = portfolio.audited_at
        ? 'Sin estrategias en la última auditoría.' : 'Sin auditoría archivada.';
      card.querySelector('.universe-table-wrap').hidden = true;
    } else {
      table.tBodies[0].append(...portfolio.strategies.map(strategyRow));
    }
    return card;
  }

  async function loadStrategies(current) {
    strategyPortfolios.replaceChildren();
    if (!select.value) {
      strategyStatus.textContent = 'Crea una cartera para ver sus estrategias.';
      return;
    }
    strategyStatus.textContent = 'Cargando estrategias…';
    try {
      const data = await request('/api/carteras/estrategias?wallet=' + encodeURIComponent(select.value));
      if (current !== walletRequest) return;
      strategyStatus.textContent = data.portfolios.length ? '' : 'La cartera no tiene portafolios.';
      strategyPortfolios.append(...data.portfolios.map(strategyPortfolio));
    } catch (failure) {
      if (current === walletRequest) strategyStatus.textContent = failure.message;
    }
  }

  function loadWalletTab() {
    const current = ++walletRequest;
    if (activeTab.id === 'wallet-general-tab') return loadSummary(current);
    if (activeTab.id === 'wallet-strategies-tab') return loadStrategies(current);
  }

  function selectTab(selected) {
    if (selected === activeTab) return;
    activeTab = selected;
    for (const tab of tabs) {
      const active = tab === activeTab;
      tab.tabIndex = active ? 0 : -1;
      tab.setAttribute('aria-selected', String(active));
      tab.classList.toggle('secondary', !active);
      byId(tab.getAttribute('aria-controls')).hidden = !active;
    }
    loadWalletTab();
  }

  function useTabKeyboard(event) {
    const index = tabs.indexOf(event.target);
    const destinations = {
      ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    };
    if (!Object.hasOwn(destinations, event.key)) return;
    event.preventDefault();
    const tab = tabs[destinations[event.key]];
    tab.focus();
    selectTab(tab);
  }

  function revisionFamily(row, byId, byUid) {
    const seen = new Set();
    let current = row;
    while (!seen.has(current.id)) {
      seen.add(current.id);
      const revision = current.revision || {};
      const parent = byId.get(revision.source_id) || byUid.get(revision.source_uid) || byUid.get(revision.root_uid);
      if (parent) {
        current = parent;
        continue;
      }
      const uid = revision.root_uid || revision.source_uid;
      return uid ? 'uid:' + uid : 'id:' + (revision.source_id || current.id);
    }
    return 'id:' + row.id;
  }

  function latestPortfolios(rows) {
    const byId = new Map(rows.map(row => [row.id, row]));
    const byUid = new Map(rows.filter(row => row.portfolio_uid).map(row => [row.portfolio_uid, row]));
    const latest = new Map();
    const ranked = rows.map(row => ({row, time: Date.parse(row.created_at) || 0}))
      .sort((a, b) => b.time - a.time || b.row.id - a.row.id);
    for (const {row} of ranked) {
      const key = revisionFamily(row, byId, byUid);
      if (!latest.has(key)) latest.set(key, row);
    }
    return [...latest.values()];
  }

  async function readPortfolios(node) {
    const scope = 'full_history';
    const url = '/api/nodes/' + encodeURIComponent(node.id) + '/portfolios?scope=' + scope;
    const data = await request(url);
    if (data.node?.broker) brokers.set(node.id, data.node.broker);
    return latestPortfolios(data.portfolios || []).map(row => ({
      node_id: node.id, scope, portfolio_id: Number(row.id), name: String(row.alias || '').trim() || row.name || '',
      created_on: String(row.created_at || '').slice(0, 10), added_on: '',
    }));
  }

  async function loadPortfolios(nodes) {
    const current = ++portfolioRequest;
    picker.disabled = true;
    add.disabled = true;
    picker.replaceChildren(new Option('Cargando portafolios…', ''));
    const results = await Promise.allSettled(nodes.map(readPortfolios));
    if (current !== portfolioRequest) return;
    const loaded = results.filter(result => result.status === 'fulfilled');
    const partial = loaded.length !== results.length;
    available = loaded.flatMap(result => result.value)
      .sort((a, b) => portfolioLabel(a).localeCompare(portfolioLabel(b), 'es'));
    const empty = partial ? 'Portafolios no disponibles' : 'Sin portafolios guardados';
    const prompt = partial ? 'Selecciona un portafolio (lista parcial)' : 'Selecciona un portafolio';
    picker.replaceChildren(new Option(available.length ? prompt : empty, ''),
      ...available.map((row, index) => new Option(portfolioLabel(row), String(index))));
    picker.disabled = !available.length;
  }

  function addMember() {
    const row = {...available[picker.value]};
    if (memberRows.some(member => member.node_id === row.node_id &&
        member.scope === row.scope && member.portfolio_id === row.portfolio_id)) {
      error.textContent = 'Ese portafolio ya está en la cartera.';
      return;
    }
    error.textContent = '';
    memberRows.push(row);
    renderMembers();
    byId('wallet-members').lastElementChild.querySelector('.wallet-comment input:required')?.focus();
  }

  async function saveWallet(event) {
    event.preventDefault();
    error.textContent = '';
    if (!memberRows.length) {
      error.textContent = 'Añade al menos un portafolio a la cartera.';
      picker.focus();
      return;
    }
    fields.disabled = true;
    byId('wallet-cancel').disabled = true;
    try {
      const wallet = await request(path, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: editingId, name: name.value, account: account.value, portfolios: memberRows}),
      });
      definitions.set(wallet.id, wallet);
      showWalletOptions(wallet.id);
      dialog.close();
      await loadWalletTab();
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      fields.disabled = false;
      byId('wallet-cancel').disabled = false;
    }
  }

  async function refreshCatalog() {
    refresh.disabled = create.disabled = configure.disabled = true;
    refreshState.textContent = 'Cargando…';
    try {
      const data = await request(path);
      const walletId = select.value;
      definitions = new Map(data.wallets.map(row => [row.id, row]));
      accounts = new Map(data.accounts.map(row => [row.key, row]));
      auditAccounts = data.audit_accounts;
      nodes = data.nodes;
      for (const node of nodes) brokers.set(node.id, node.broker);
      account.replaceChildren(new Option(data.accounts.length ? 'Selecciona una cuenta real' : 'Sin cuentas configuradas', ''),
        ...data.accounts.map(row => new Option(row.login + ' · ' + row.server, row.key)));
      showWalletOptions(walletId);
      await loadWalletTab();
      refreshState.textContent = '';
    } catch (failure) {
      refreshState.textContent = failure.message;
    } finally {
      refresh.disabled = false;
      create.disabled = !accounts.size;
      configure.disabled = !select.value;
    }
  }

  for (const tab of tabs) tab.addEventListener('click', () => selectTab(tab));
  byId('wallet-tabs').addEventListener('keydown', useTabKeyboard);
  select.addEventListener('change', loadWalletTab);
  configure.addEventListener('click', () => openWallet(definitions.get(select.value)));
  create.addEventListener('click', () => openWallet());
  byId('wallet-cancel').addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (fields.disabled) event.preventDefault(); });
  account.addEventListener('change', () => {
    for (const row of memberRows) row.copy_comment = '';
    renderMembers();
  });
  remainder.addEventListener('change', () => {
    memberRows.forEach((row, index) => { row.receives_remainder = String(index) === remainder.value; });
    renderMembers();
  });
  picker.addEventListener('change', () => { add.disabled = !picker.value; });
  add.addEventListener('click', addMember);
  byId('wallet-form').addEventListener('submit', saveWallet);
  refresh.addEventListener('click', refreshCatalog);
  // La configuración puede cambiar en otra pestaña o con el manager recién
  // desplegado: al volver a la pantalla se relee y se recalcula, salvo si
  // se está editando, para no pisar el formulario abierto.
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && !dialog.open && !refresh.disabled) refreshCatalog();
  });
  refreshCatalog();
})();
