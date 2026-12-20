// El motor de Mejorar: redistribuye los lotes de la cartera sin pasar del
// valle máximo. Lo hace `/api/carteras/optimizar` en un hilo del manager; aquí
// se pide, se sigue (barra, fase y log, como el laboratorio y UBS), se pinta
// la cartera mejorada con la misma plantilla que la actual y se guarda, también
// a mitad de la búsqueda: cada reparto que acepta el motor cumple el tope.
window.WalletOptimize = (() => {
  const byId = id => document.getElementById(id);
  const base = '/api/carteras/optimizar';
  const POLL_MS = 1500;
  const RESULT_EVERY_MS = 4000;
  const IMPROVED = {
    title: 'Backtest de la cartera con los lotes mejorados',
    note: 'Los mismos cierres a 0,01 y el mismo corte que la cartera actual, con el reparto de lotes del motor.',
    chart: 'Net histórico de la cartera mejorada',
    allIncluded: 'Las mismas que la cartera actual',
  };

  function mount(request) {
    const {money, percent, amount, day, tone} = WalletImprove;
    const panel = byId('wallet-optimize');
    const form = byId('wallet-optimize-form');
    const start = byId('wallet-optimize-start');
    const stop = byId('wallet-optimize-stop');
    const monitor = byId('wallet-optimize-monitor');
    const logToggle = byId('wallet-optimize-log-toggle');
    const saveForm = byId('wallet-optimize-save-form');
    const status = byId('wallet-optimize-status');
    const result = byId('wallet-optimize-result');
    let wallet = '';
    let isCurrent = () => false;
    let timer = null;
    let shownVersion = -1;
    let resultAt = 0;
    let showingSaved = '';
    let logVisible = false;
    let currency = '';
    let engines = new Map();
    const engineLabel = key => engines.get(key) || key || '—';
    // Las guardadas antes de existir el selector las hizo la v1, la única que había.
    const savedEngine = row => row.settings?.engine || 'v1';
    let formFor = '';
    // Lanzada desde esta pantalla: la barra y el log se quedan a la vista al terminar.
    let ranHere = false;

    const post = (action, body = {}) => request(base + '/' + action, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({wallet, ...body}),
    });
    const lot = value => (value == null ? '—' : Number(value).toFixed(2).replace('.', ','));
    const signed = (value, format) => (value > 0 ? '+' : value < 0 ? '−' : '') + format(Math.abs(value));

    // El tope de ramas sólo lo usa la v3.
    // Oculto también va desactivado, para que su validación no bloquee el formulario de la v1 o la v2.
    function showCombinations() {
      const off = form.elements.engine.value !== 'v3';
      byId('wallet-optimize-combinations').hidden = off;
      form.elements.max_combinations.disabled = off;
    }
    form.elements.engine.addEventListener('change', showCombinations);

    function renderForm(state) {
      form.elements.engine.replaceChildren(...state.engines.map(row => new Option(row.label, row.key)));
      form.elements.engine.value = state.settings.engine;
      form.elements.max_combinations.value = state.settings.max_combinations ?? 2000;
      showCombinations();
      form.elements.max_valley_pct.value = state.settings.max_valley_pct;
      form.elements.max_multiple.value = state.settings.max_multiple;
      form.elements.allow_zero.checked = Boolean(state.settings.allow_zero);
      byId('wallet-optimize-locked').replaceChildren(...state.portfolios.map(row => {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.name = 'locked';
        box.value = row.key;
        box.checked = state.settings.locked.includes(row.key);
        label.append(box, ' ' + row.name);
        return label;
      }));
    }

    function savedRow(row) {
      const line = document.createElement('tr');
      const unit = row.baseline?.currency || currency;
      const cells = [row.name, savedEngine(row), new Date(row.created_at).toLocaleString('es-ES'),
        '−' + money(row.drawdown, unit), money(row.net, unit), String(row.changed ?? '—')];
      for (const text of cells) {
        const element = document.createElement('td');
        element.textContent = text;
        line.append(element);
      }
      line.children[1].title = engineLabel(savedEngine(row));
      const actions = document.createElement('td');
      const view = Object.assign(document.createElement('button'), {type: 'button', className: 'secondary', textContent: 'Ver'});
      view.addEventListener('click', () => showSaved(row));
      const remove = Object.assign(document.createElement('button'), {type: 'button', className: 'danger', textContent: 'Borrar'});
      remove.addEventListener('click', () => removeSaved(row));
      actions.append(view, ' ', remove);
      line.append(actions);
      return line;
    }

    function renderSaved(rows) {
      byId('wallet-optimize-saved').replaceChildren(...rows.map(savedRow));
      byId('wallet-optimize-saved-box').hidden = !rows.length;
    }

    function renderJob(job) {
      const running = job?.status === 'running';
      start.disabled = running;
      stop.disabled = !running;
      monitor.hidden = !(job && (running || logVisible || ranHere));
      logToggle.textContent = monitor.hidden ? 'Ver log' : 'Ocultar log';
      saveForm.hidden = !(job?.best?.feasible);
      if (!job) return;
      const progress = Math.round((job.progress || 0) * 100);
      byId('wallet-optimize-bar').style.width = progress + '%';
      byId('wallet-optimize-percent').textContent = progress + ' %';
      byId('wallet-optimize-phase').textContent = (job.error ? job.message + ': ' + job.error : job.message) || 'Calculando…';
      const best = job.best;
      const balance = job.baseline?.balance;
      byId('wallet-optimize-best').textContent = best && job.baseline
        ? 'Mejor reparto: net ' + money(best.net, currency) + ' (' + signed(best.net - job.baseline.net, value => money(value, currency))
          + ') · valle ' + money(best.drawdown, currency) + (balance ? ' (' + percent.format(best.drawdown / balance) + ')' : '')
          + ' · tope ' + money(job.limit, currency)
          + (best.bound ? ' · el mejor posible no pasa de ' + money(best.bound, currency) + ' (llega al '
            + percent.format(best.net / best.bound) + ')' : '')
        : '';
      const log = byId('wallet-optimize-log');
      log.textContent = job.log.length ? job.log.join('\n') : 'Sin líneas de log todavía.';
      log.scrollTop = log.scrollHeight;
    }

    function cell(text, className = '') {
      const element = document.createElement('td');
      element.textContent = text;
      element.className = className;
      return element;
    }

    function renderChanges(rows) {
      byId('wallet-optimize-changes').replaceChildren(...rows.map(row => {
        const line = document.createElement('tr');
        line.className = row.locked ? 'locked' : '';
        line.append(cell(row.name), cell(row.portfolio + (row.locked ? ' (fijo)' : '')), cell(lot(row.before)),
          cell(lot(row.after)), cell(row.delta ? signed(row.delta, lot) : '=', tone(row.delta)),
          cell(amount.format(row.net_before)), cell(amount.format(row.net_after), tone(row.net_after - row.net_before)));
        return line;
      }));
    }

    // Valle: menos es mejor, así que su diferencia se pinta al revés.
    function renderCompare(current, improved) {
      const share = data => (data.balance > 0 ? percent.format(data.drawdown / data.balance) : '—');
      const rows = [
        ['Valle máximo (DD)', current.drawdown, improved.drawdown, true],
        ['Valle máximo, % del balance', null, null, true],
        ['Net profit', current.net, improved.net, false],
        ['Net medio mensual', current.monthly_average, improved.monthly_average, false],
      ];
      byId('wallet-optimize-compare').replaceChildren(...rows.map(([label, before, after, lower]) => {
        const line = document.createElement('tr');
        const title = Object.assign(document.createElement('th'), {scope: 'row', textContent: label});
        if (before == null) {
          const points = (improved.drawdown - current.drawdown) / (current.balance || 1);
          line.append(title, cell(share(current)), cell(share(improved)),
            cell(current.balance > 0 ? signed(points * 100, value => amount.format(value)) + ' pp' : '—', tone(lower ? -points : points)));
          return line;
        }
        const delta = after - before;
        const relative = before ? ' (' + signed(delta / Math.abs(before), value => percent.format(value)) + ')' : '';
        line.append(title, cell(money(before, currency)), cell(money(after, currency)),
          cell(signed(delta, value => money(value, currency)) + relative, tone(lower ? -delta : delta)));
        return line;
      }));
    }

    function renderResult(data, heading, note) {
      currency = data.currency;
      byId('wallet-optimize-title').textContent = heading;
      byId('wallet-optimize-note').textContent = note;
      WalletImprove.render(byId('wallet-optimize-history'), data, IMPROVED);
      renderChanges(data.changes);
      renderCompare(data.current, data);
      result.hidden = false;
    }

    async function refreshResult(job, force) {
      if (showingSaved || !job?.best || job.version === shownVersion) return;
      if (!force && Date.now() - resultAt < RESULT_EVERY_MS) return;
      resultAt = Date.now();
      const data = await request(base + '/resultado?wallet=' + encodeURIComponent(wallet));
      if (!isCurrent() || showingSaved) return;
      shownVersion = data.version;
      const live = job.status === 'running' ? 'Mejor reparto hasta ahora, la búsqueda sigue · ' : '';
      renderResult(data, 'Cartera mejorada',
        live + 'Motor ' + engineLabel(job.settings.engine) + ' · ' + data.changed + ' lotes cambiados · tope de valle ' + money(data.limit, data.currency)
        + (data.feasible ? '' : ' · todavía por encima del tope'));
    }

    async function poll(first = false) {
      clearTimeout(timer);
      timer = null;
      if (!isCurrent()) return;
      try {
        const state = await request(base + '?wallet=' + encodeURIComponent(wallet));
        if (!isCurrent()) return;
        currency = state.job?.baseline?.currency || currency;
        engines = new Map(state.engines.map(row => [row.key, row.label]));
        // El formulario se rellena una vez por cartera: una relectura no pisa lo que se está tecleando.
        if (first && formFor !== wallet) {
          renderForm(state);
          formFor = wallet;
        }
        renderJob(state.job);
        renderSaved(state.proposals);
        const running = state.job?.status === 'running';
        await refreshResult(state.job, !running);
        if (running && isCurrent()) timer = setTimeout(poll, POLL_MS);
      } catch (failure) {
        if (isCurrent()) status.textContent = failure.message;
      }
    }

    async function showSaved(row) {
      showingSaved = row.id;
      status.textContent = 'Calculando «' + row.name + '» con los lotes y cierres de hoy…';
      try {
        const data = await request(base + '/propuesta?wallet=' + encodeURIComponent(wallet) + '&id=' + encodeURIComponent(row.id));
        if (!isCurrent() || showingSaved !== row.id) return;
        status.textContent = '';
        renderResult(data, row.name, 'Guardada el ' + day(row.created_at) + ' · motor ' + engineLabel(savedEngine(row))
          + ' · ' + data.changed + ' lotes cambiados'
          + (data.missing ? ' · ' + data.missing + ' estrategias ya no están en la cartera' : ''));
        result.scrollIntoView({behavior: 'smooth', block: 'start'});
      } catch (failure) {
        if (isCurrent()) status.textContent = failure.message;
      }
    }

    async function removeSaved(row) {
      if (!confirm('¿Borrar la cartera mejorada «' + row.name + '»?')) return;
      try {
        const state = await post('borrar', {id: row.id});
        renderSaved(state.proposals);
        if (showingSaved === row.id) {
          showingSaved = '';
          result.hidden = true;
          shownVersion = -1;
        }
      } catch (failure) {
        status.textContent = failure.message;
      }
    }

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const elements = form.elements;
      start.disabled = true;
      status.textContent = '';
      try {
        await post('iniciar', {
          engine: elements.engine.value, max_valley_pct: Number(elements.max_valley_pct.value), max_multiple: Number(elements.max_multiple.value),
          allow_zero: elements.allow_zero.checked, max_combinations: Number(elements.max_combinations.value),
          locked: [...form.querySelectorAll('input[name="locked"]:checked')].map(box => box.value),
        });
        showingSaved = '';
        shownVersion = -1;
        ranHere = true;
        result.hidden = true;
        poll();
      } catch (failure) {
        start.disabled = false;
        status.textContent = failure.message;
      }
    });

    stop.addEventListener('click', async () => {
      stop.disabled = true;
      try {
        renderJob((await post('detener')).job);
      } catch (failure) {
        status.textContent = failure.message;
      }
    });

    logToggle.addEventListener('click', () => {
      logVisible = monitor.hidden;
      ranHere = false;
      poll();
    });

    saveForm.addEventListener('submit', async event => {
      event.preventDefault();
      const note = byId('wallet-optimize-save-note');
      try {
        const {saved} = await post('guardar', {name: byId('wallet-optimize-name').value});
        note.textContent = 'Guardada como «' + saved.name + '»' + (saved.complete ? '.' : ' (la búsqueda sigue; puedes guardar otra al terminar).');
        byId('wallet-optimize-name').value = '';
        poll();
      } catch (failure) {
        note.textContent = failure.message;
      }
    });

    function load(selected, current) {
      if (selected !== wallet) {
        ranHere = false;
        showingSaved = '';
        shownVersion = -1;
        result.hidden = true;
        byId('wallet-optimize-save-note').textContent = '';
      }
      wallet = selected;
      isCurrent = current;
      status.textContent = '';
      panel.hidden = !wallet;
      if (wallet) poll(true);
    }

    return {load};
  }

  return {mount};
})();
