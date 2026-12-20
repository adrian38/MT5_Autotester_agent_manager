window.WalletStrategies = (() => {
  const byId = id => document.getElementById(id);
  const path = '/api/carteras/estrategias';
  const lotFormat = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 8, useGrouping: false});
  const targetLotFormat = new Intl.NumberFormat('es-ES', {maximumFractionDigits: 5, useGrouping: false});
  const percentFormat = new Intl.NumberFormat('es-ES', {style: 'percent', maximumFractionDigits: 2});
  const dateFormat = new Intl.DateTimeFormat('es-ES', {dateStyle: 'short'});
  const timeFormat = new Intl.DateTimeFormat('es-ES', {timeStyle: 'short'});

  function showOpening(cell, value) {
    const opened = new Date(value);
    if (Number.isNaN(opened.getTime())) {
      cell.textContent = '—';
      return;
    }
    const time = document.createElement('time');
    time.dateTime = opened.toISOString();
    for (const format of [dateFormat, timeFormat]) {
      const part = document.createElement('span');
      part.textContent = format.format(opened);
      time.append(part);
    }
    cell.append(time);
  }

  function mount(request, reload) {
    const status = byId('wallet-strategies-status');
    const portfolios = byId('wallet-strategy-portfolios');
    const template = byId('wallet-strategy-portfolio');
    const dialog = byId('wallet-lot-dialog');
    const fields = byId('wallet-lot-fields');
    const input = byId('wallet-lot');
    const reset = byId('wallet-lot-reset');
    const error = byId('wallet-lot-error');
    let editing;

    function openEditor(wallet, account, portfolio, strategy) {
      editing = {wallet, account, portfolio: portfolio.key, candidate_id: strategy.candidate_id};
      byId('wallet-lot-strategy').textContent = [portfolio.name, strategy.name].filter(Boolean).join(' · ');
      input.value = strategy.lot == null ? '' : lotFormat.format(strategy.lot);
      reset.hidden = !strategy.lot_is_manual;
      error.textContent = '';
      dialog.showModal();
      input.select();
    }

    async function saveLot(event) {
      event.preventDefault();
      const lot = event.submitter === reset ? null : Number(input.value.replace(',', '.'));
      if (lot !== null && (!Number.isFinite(lot) || lot <= 0)) {
        error.textContent = 'Introduce un lote mayor que cero.';
        input.focus();
        return;
      }
      error.textContent = '';
      fields.disabled = true;
      try {
        await request(path, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...editing, lot}),
        });
        dialog.close();
        byId('wallet-strategies-tab').focus();
        await reload();
      } catch (failure) {
        error.textContent = failure.message;
      } finally {
        fields.disabled = false;
      }
    }

    function riskDetails(risk, account) {
      const end = risk.history_through.split('-').reverse().join('/');
      const money = new Intl.NumberFormat('es-ES', {style: 'currency', currency: account.currency});
      return `Reportes hasta el ${end} · DD a 0,01 lotes ${money.format(risk.max_drawdown_at_001)} · Saldo ${money.format(account.balance)}`;
    }

    function showRisk(row, risk, account) {
      const observed = row.insertCell();
      const target = row.insertCell();
      observed.textContent = risk?.percent == null ? '—' : percentFormat.format(risk.percent / 100);
      target.textContent = risk?.target_lot == null ? '—' : targetLotFormat.format(risk.target_lot);
      observed.title = risk?.percent == null ? 'Requiere lote, saldo e histórico de la estrategia' : riskDetails(risk, account);
      target.title = risk?.target_lot == null ? 'Requiere saldo y drawdown histórico positivo' : riskDetails(risk, account);
    }

    function strategyRow(strategy, account, edit) {
      const row = document.createElement('tr');
      const name = document.createElement('th');
      name.scope = 'row';
      name.textContent = strategy.name;
      if (strategy.exclusion) {
        row.classList.add('member-excluded');
        const label = document.createElement('small');
        label.className = 'member-excluded-chip';
        label.textContent = LiveAuditReproduction.exclusionLabel(strategy.exclusion);
        name.append(label);
      }
      row.append(name);
      const lot = row.insertCell();
      lot.textContent = strategy.lot == null ? 'Sin lectura' : lotFormat.format(strategy.lot);
      if (strategy.lot_is_manual) {
        const label = document.createElement('small');
        label.textContent = 'Manual';
        lot.append(label);
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary wallet-strategy-edit';
      button.textContent = 'Editar';
      button.setAttribute('aria-label', 'Editar lote de ' + strategy.name);
      button.addEventListener('click', edit);
      lot.append(button);
      showRisk(row, strategy.historical_risk, account);
      row.insertCell().textContent = strategy.symbol || '—';
      showOpening(row.insertCell(), strategy.opened_at);
      return row;
    }

    function portfolioCard(wallet, account, portfolio) {
      const card = template.content.firstElementChild.cloneNode(true);
      const name = portfolio.name || '#' + portfolio.portfolio_id;
      card.querySelector('h2').textContent = name;
      const description = card.querySelector('.subtitle');
      description.textContent = 'Cuenta de la cartera ' + account.login + ' · ' + account.server;
      const table = card.querySelector('table');
      table.setAttribute('aria-label', 'Estrategias de ' + name);
      if (account.target_risk_percent != null) {
        table.querySelector('[data-target-risk]').textContent = 'Lote al ' + percentFormat.format(account.target_risk_percent / 100);
      }
      if (!portfolio.strategies.length) {
        description.textContent = portfolio.audited_at
          ? 'Sin estrategias en la última auditoría.' : 'Sin auditoría archivada.';
        card.querySelector('.universe-table-wrap').hidden = true;
      } else {
        table.tBodies[0].append(...portfolio.strategies.map(strategy =>
          strategyRow(strategy, account, () => openEditor(wallet, account.account, portfolio, strategy))));
      }
      return card;
    }

    async function load(wallet, isCurrent) {
      portfolios.replaceChildren();
      if (!wallet) {
        status.textContent = 'Crea una cartera para ver sus estrategias.';
        return;
      }
      status.textContent = 'Cargando estrategias…';
      try {
        const data = await request(path + '?wallet=' + encodeURIComponent(wallet));
        if (!isCurrent()) return;
        status.textContent = data.portfolios.length ? '' : 'La cartera no tiene portafolios.';
        portfolios.append(...data.portfolios.map(portfolio => portfolioCard(wallet, data, portfolio)));
      } catch (failure) {
        if (isCurrent()) status.textContent = failure.message;
      }
    }

    byId('wallet-lot-form').addEventListener('submit', saveLot);
    byId('wallet-lot-cancel').addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', event => { if (fields.disabled) event.preventDefault(); });
    return {load};
  }

  return {mount};
})();
