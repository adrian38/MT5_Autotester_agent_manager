(() => {
  const byId = id => document.getElementById(id);
  const account = byId('wallet-account');
  const filter = byId('wallet-filter');
  const node = byId('wallet-node');
  const scope = byId('wallet-scope');
  const portfolio = byId('wallet-portfolio');
  const dialog = byId('wallet-dialog');
  const comment = byId('wallet-comment');
  const save = byId('wallet-save');
  const error = byId('wallet-error');
  const formError = byId('wallet-form-error');
  const formatNumber = new Intl.NumberFormat('es-ES', {maximumFractionDigits: 2});
  const scopes = {full_history: 'UBS', monthly: 'Mensual', grid: 'Grid'};
  let nodeNames = {};
  let page = 1;
  let detailRequest = 0;
  let portfolioRequest = 0;

  function element(tag, value) {
    const item = document.createElement(tag);
    item.textContent = value;
    return item;
  }

  function message(target, value = '') {
    target.textContent = value;
    target.hidden = !value;
  }

  async function request(url, options = {}) {
    const response = await fetch(url, {cache: 'no-store', ...options});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
    return data;
  }

  function money(value, currency) {
    return formatNumber.format(value) + (currency ? ' ' + currency : '');
  }

  function date(value) {
    return value ? value.slice(0, 16).replace('T', ' ') : '—';
  }

  function portfolioName(row) {
    return row.name || '#' + row.portfolio_id;
  }

  function origin(row) {
    return [nodeNames[row.node_id] || row.node_id, scopes[row.scope], '#' + row.portfolio_id].join(' · ');
  }

  function action(label, callback) {
    const button = element('button', label);
    button.type = 'button';
    button.className = 'secondary';
    button.addEventListener('click', callback);
    return button;
  }

  async function saveRule(body) {
    await request('/api/carteras', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({account: account.value, ...body}),
    });
  }

  async function removeRule(value, group) {
    if (!confirm('¿Quitar la asociación de «' + value + '» con ' + portfolioName(group) + '?')) return;
    try {
      await saveRule({comment: value, remove: true});
      page = 1;
      filter.value = '';
      await loadDetail();
    } catch (failure) {
      message(error, failure.message);
    }
  }

  function renderGroup(row, data) {
    const card = element('article', '');
    card.className = 'panel-card wallet-group';
    card.append(element('h3', row.key === 'unassigned' ? row.name : portfolioName(row)));
    if (row.node_id) card.append(element('p', origin(row)));
    if (row.audits?.length) {
      const links = element('div', '');
      links.className = 'wallet-audits';
      for (const audit of row.audits) {
        const label = audit.active ? 'Auditoría activa · Ver análisis' : 'Auditoría configurada · Ver análisis';
        const link = element('a', label);
        const query = new URLSearchParams({node: row.node_id, audit: audit.id});
        link.href = '/live_audit_analysis.html?' + query;
        links.append(link);
      }
      card.append(links);
    }
    if (data.available) {
      const counts = row.closed + ' cerradas' + (data.open_available ? ' · ' + row.open + ' abiertas' : '');
      card.append(element('p', counts), element('strong', money(row.net, data.currency)));
    }
    if (row.comments.length) {
      const comments = element('div', '');
      comments.className = 'wallet-comments';
      for (const value of row.comments) {
        const button = action(value + ' ×', () => removeRule(value, row));
        button.setAttribute('aria-label', 'Quitar asociación del comentario ' + value);
        comments.append(button);
      }
      card.append(comments);
    }
    return card;
  }

  function renderOperations(data) {
    const groups = new Map(data.groups.map(group => [group.key, group]));
    const rows = data.operations.map(operation => {
      const row = element('tr', '');
      const group = groups.get(operation.portfolio);
      const closed = operation.status === 'closed';
      row.append(...[
        date(operation.close_time || operation.open_time), operation.position_id,
        operation.symbol, operation.side === 'sell' ? 'Venta' : 'Compra',
        formatNumber.format(operation.volume),
      ].map(value => element('td', value)));
      const code = element('td', operation.comment || '—');
      const owner = element('td', portfolioName(group));
      if (operation.portfolio === 'unassigned' && operation.comment) {
        owner.replaceChildren(action('Asociar', () => openDialog(operation.comment)));
      } else if (operation.attribution) {
        owner.append(element('small', operation.attribution === 'audit' ? 'Por auditoría' : 'Por comentario'));
      }
      row.append(code, owner, element('td', closed ? money(operation.profit, data.currency) : 'Abierta'));
      return row;
    });
    if (!rows.length) {
      const row = element('tr', '');
      const cell = element('td', 'No hay operaciones para mostrar.');
      cell.colSpan = 8;
      row.append(cell);
      rows.push(row);
    }
    byId('wallet-operations').replaceChildren(...rows);
  }

  function renderDetail(data, selected) {
    filter.replaceChildren(new Option('Todos', ''), ...data.groups.map(group =>
      new Option(portfolioName(group) + (group.node_id ? ' · ' + origin(group) : ''), group.key)));
    filter.value = data.groups.some(group => group.key === selected) ? selected : '';
    byId('wallet-groups').replaceChildren(...data.groups.map(group => renderGroup(group, data)));
    const labels = {
      snapshot: 'Último sondeo: ' + date(data.updated_at) + ' · Neto en moneda de la cuenta',
      audit: 'Cierres que constan en auditorías archivadas · Última auditoría: ' + date(data.updated_at),
    };
    const status = labels[data.source] || 'La cuenta todavía no tiene operaciones en el sondeo ni en una auditoría archivada.';
    byId('wallet-status').textContent = status;
    renderOperations(data);
    const pages = Math.max(1, Math.ceil(data.total / data.page_size));
    byId('wallet-page').textContent = 'Página ' + page + ' de ' + pages + ' · ' + data.total + ' operaciones';
    byId('wallet-prev').disabled = page <= 1;
    byId('wallet-next').disabled = page >= pages;
    byId('wallet-content').hidden = false;
  }

  async function loadDetail() {
    const current = ++detailRequest;
    message(error);
    if (!account.value) {
      byId('wallet-content').hidden = true;
      return;
    }
    const selected = filter.value;
    const query = new URLSearchParams({account: account.value, portfolio: selected, page});
    try {
      const data = await request('/api/carteras?' + query);
      if (current !== detailRequest) return;
      if (page > 1 && (page - 1) * data.page_size >= data.total) {
        page = 1;
        await loadDetail();
        return;
      }
      renderDetail(data, selected);
    } catch (failure) {
      if (current === detailRequest) message(error, failure.message);
    }
  }

  async function refresh() {
    const refreshButton = byId('refresh');
    refreshButton.disabled = true;
    byId('refresh-state').textContent = 'Cargando…';
    message(error);
    try {
      const data = await request('/api/carteras');
      const previous = account.value;
      const options = data.accounts.map(row => {
        const parts = [...row.names, row.login + ' · ' + row.server];
        return new Option(parts.join(' · '), row.key);
      });
      account.replaceChildren(...options);
      if (data.accounts.some(row => row.key === previous)) account.value = previous;
      nodeNames = Object.fromEntries(data.nodes.map(item => [item.id, item.name]));
      node.replaceChildren(...data.nodes.map(item => new Option(item.name, item.id)));
      byId('wallet-add').disabled = !account.value || !node.value;
      byId('refresh-state').textContent = data.accounts.length ? '' : 'No hay cuentas comerciales configuradas.';
      await loadDetail();
    } catch (failure) {
      message(error, failure.message);
      byId('refresh-state').textContent = '';
    } finally {
      refreshButton.disabled = false;
    }
  }

  async function loadPortfolios() {
    const current = ++portfolioRequest;
    save.disabled = true;
    message(formError);
    portfolio.replaceChildren(new Option('Cargando…', ''));
    try {
      const path = '/api/nodes/' + encodeURIComponent(node.value) + '/portfolios?scope=' + scope.value;
      const data = await request(path);
      if (current !== portfolioRequest) return;
      const rows = data.portfolios || [];
      const options = rows.map(row => {
        const name = row.alias || row.name || '';
        const option = new Option('#' + row.id + (name ? ' · ' + name : ''), row.id);
        option.dataset.name = name;
        return option;
      });
      portfolio.replaceChildren(new Option(rows.length ? 'Selecciona un portafolio' : 'No hay portafolios', ''),
        ...options);
      save.disabled = !rows.length;
    } catch (failure) {
      if (current !== portfolioRequest) return;
      portfolio.replaceChildren(new Option('No se pudieron leer los portafolios', ''));
      message(formError, failure.message);
    }
  }

  function openDialog(value = '') {
    comment.value = value;
    dialog.showModal();
    loadPortfolios();
  }

  byId('wallet-form').addEventListener('submit', async event => {
    event.preventDefault();
    save.disabled = true;
    message(formError);
    try {
      await saveRule({
        comment: comment.value, node_id: node.value, scope: scope.value,
        portfolio_id: portfolio.value, name: portfolio.selectedOptions[0].dataset.name,
      });
      dialog.close();
      page = 1;
      await loadDetail();
    } catch (failure) {
      message(formError, failure.message);
    } finally {
      save.disabled = false;
    }
  });
  byId('wallet-add').addEventListener('click', () => openDialog());
  byId('wallet-cancel').addEventListener('click', () => dialog.close());
  byId('refresh').addEventListener('click', refresh);
  node.addEventListener('change', loadPortfolios);
  scope.addEventListener('change', loadPortfolios);
  account.addEventListener('change', () => {
    byId('wallet-content').hidden = true;
    filter.value = '';
    page = 1;
    loadDetail();
  });
  filter.addEventListener('change', () => { page = 1; loadDetail(); });
  byId('wallet-prev').addEventListener('click', () => { page -= 1; loadDetail(); });
  byId('wallet-next').addEventListener('click', () => { page += 1; loadDetail(); });
  refresh();
})();
