window.WalletStrategies = (() => {
  const byId = id => document.getElementById(id);
  const path = '/api/carteras/estrategias';
  const lotFormat = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 8, useGrouping: false});
  const formulaLotFormat = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 4, useGrouping: false});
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

    let equivalenceNotes = 0;

    const isoDay = value => value ? value.split('-').reverse().join('/') : '¿?';

    // El DD histórico de un miembro UBS no es una pasada de 2020 a hoy: es el
    // mayor de varios reportes medidos por separado. Nombrar sólo el ganador
    // («Final Tick 6M») hacía creer que el resto no contaba.
    function drawdownOrigin(segments, period) {
      if (segments.length > 1) {
        const winner = segments.reduce((worst, row) => row.max_drawdown > worst.max_drawdown ? row : worst);
        return `mayor DD de equidad de los ${segments.length} reportes: ${winner.label}`;
      }
      if (segments.length === 1) {
        return `DD máx. de equidad de ${segments[0].label} ${isoDay(segments[0].start)}–${isoDay(segments[0].end)}`;
      }
      return 'DD máx. de equity del reporte, ' + period;
    }

    function showRisk(cell, risk, account, segments = []) {
      if (!risk) {
        cell.textContent = '—';
        cell.title = 'Requiere saldo y DD a 0,01 lotes de la estrategia';
        return;
      }
      const money = new Intl.NumberFormat('es-ES', {style: 'currency', currency: account.currency});
      const lot = new Intl.NumberFormat('es-ES', {maximumFractionDigits: 4, useGrouping: false});
      const source = risk.drawdown_source === 'autolot'
        ? 'Excel de autolote'
        : drawdownOrigin(segments, risk.report_period);
      cell.textContent = risk.percent == null ? '—' : percentFormat.format(risk.percent / 100);
      cell.title = [
        risk.percent == null ? 'Requiere lote' : 'DD × (lote / 0,01) / saldo',
        `DD a 0,01 lotes ${money.format(risk.max_drawdown_at_001)} (${source})`,
        `Saldo ${money.format(account.balance)}`,
        risk.target_lot == null ? '' : `Lote al ${percentFormat.format(risk.target_percent / 100)}: ${lot.format(risk.target_lot)}`,
      ].filter(Boolean).join(' · ');
      if (risk.lot_equivalence) showEquivalence(cell, risk.lot_equivalence);
    }

    // El DD se midió en otro bróker con otro contrato (la plata de ICTrading
    // en RoboForex): el «i» explica por qué el riesgo divide el lote.
    function showEquivalence(cell, equivalence) {
      const button = document.createElement('button');
      const note = document.createElement('small');
      note.className = 'wallet-risk-note';
      note.id = 'wallet-risk-note-' + (++equivalenceNotes);
      note.textContent = equivalence.note;
      note.hidden = true;
      button.type = 'button';
      button.className = 'secondary wallet-risk-info';
      button.textContent = 'i';
      button.title = equivalence.note;
      button.setAttribute('aria-label', 'Equivalencia de lotes: ' + equivalence.note);
      button.setAttribute('aria-controls', note.id);
      button.setAttribute('aria-expanded', 'false');
      button.addEventListener('click', () => {
        note.hidden = !note.hidden;
        button.setAttribute('aria-expanded', String(!note.hidden));
      });
      cell.append(button, note);
    }

    function showHistoricalDrawdown(cell, strategy, account) {
      if (strategy.historical_dd_001 == null) {
        cell.textContent = '—';
        cell.title = 'Sin DD máximo de equity en el reporte';
        return;
      }
      const money = new Intl.NumberFormat('es-ES', {style: 'currency', currency: account.currency});
      const segments = strategy.historical_dd_segments || [];
      cell.textContent = money.format(strategy.historical_dd_001);
      if (segments.length < 2) {
        cell.title = segments.length
          ? `DD máximo de equidad de ${segments[0].label} (${isoDay(segments[0].start)} – ${isoDay(segments[0].end)}), a 0,01 lotes`
          : `DD máximo de equity del reporte (${strategy.historical_dd_period}), a 0,01 lotes`;
        return;
      }
      const worst = Math.max(...segments.map(row => row.max_drawdown));
      const label = document.createElement('small');
      label.textContent = `mayor de ${segments.length} reportes`;
      cell.append(label);
      cell.title = [
        `Mayor DD de equidad de los ${segments.length} reportes, a 0,01 lotes:`,
        ...segments.map(row => `· ${row.label} (${isoDay(row.start)} – ${isoDay(row.end)}): ${money.format(row.max_drawdown)}` +
          (row.max_drawdown === worst ? ' ← el mayor' : '')),
        'Cada reporte se mide por separado: no es una pasada continua.',
      ].join('\n');
    }

    function showValley(cell, strategy, account) {
      if (strategy.valley_001 == null) {
        cell.textContent = '—';
        cell.title = 'Sin cierres históricos de la estrategia';
        return;
      }
      const money = new Intl.NumberFormat('es-ES', {style: 'currency', currency: account.currency});
      const end = strategy.valley_through.split('-').reverse().join('/');
      cell.textContent = money.format(strategy.valley_001);
      cell.title = `Peor caída de la suma de cierres hasta el ${end}, a 0,01 lotes`;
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
      if (strategy.lot_source === 'autolot') {
        const risk = strategy.historical_risk;
        lot.textContent = formulaLotFormat.format(strategy.lot);
        const label = document.createElement('small');
        label.textContent = 'Fórmula al ' + percentFormat.format(risk.target_percent / 100);
        lot.title = 'Saldo × riesgo × 0,01 / DD a 0,01 lotes del Excel de autolote';
        lot.append(label);
        showRisk(row.insertCell(), risk, account, strategy.historical_dd_segments || []);
        showHistoricalDrawdown(row.insertCell(), strategy, account);
        showValley(row.insertCell(), strategy, account);
        row.insertCell().textContent = strategy.symbol || '—';
        showOpening(row.insertCell(), strategy.opened_at);
        return row;
      }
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
      showRisk(row.insertCell(), strategy.historical_risk, account, strategy.historical_dd_segments || []);
      showHistoricalDrawdown(row.insertCell(), strategy, account);
      showValley(row.insertCell(), strategy, account);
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
      if (portfolio.lot_basis) {
        const basis = document.createElement('p');
        basis.className = 'subtitle wallet-lot-basis';
        basis.textContent = (portfolio.lot_basis.mode === 'autolot' ? 'Lote por fórmula. ' : 'Lote leído o manual. ') +
          portfolio.lot_basis.reason;
        description.after(basis);
      }
      const table = card.querySelector('table');
      table.setAttribute('aria-label', 'Estrategias de ' + name);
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

    // quiet: relectura de fondo (al volver a la pestaña); la lista que ya se
    // ve se queda hasta que llega la nueva, en lugar de vaciarse.
    async function load(wallet, isCurrent, quiet = false) {
      if (!wallet) {
        portfolios.replaceChildren();
        status.textContent = 'Crea una cartera para ver sus estrategias.';
        return;
      }
      if (!quiet) {
        portfolios.replaceChildren();
        status.textContent = 'Cargando estrategias…';
      }
      try {
        const data = await request(path + '?wallet=' + encodeURIComponent(wallet));
        if (!isCurrent()) return;
        status.textContent = data.portfolios.length ? '' : 'La cartera no tiene portafolios.';
        portfolios.replaceChildren(...data.portfolios.map(portfolio => portfolioCard(wallet, data, portfolio)));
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
