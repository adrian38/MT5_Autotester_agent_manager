// Mejorar: el net histórico de la cartera con los lotes de Estrategias y sus
// cinco peores valles. Lo calcula `/api/carteras/mejorar` sumando el backtest
// de cada estrategia a 0,01 por `lote / 0,01`; aquí sólo se pinta, con la
// misma curva y el mismo selector de valles que General.
window.WalletImprove = (() => {
  const byId = id => document.getElementById(id);
  const path = '/api/carteras/mejorar';
  const amount = new Intl.NumberFormat('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const REASONS = {
    excluded: 'excluida del portafolio',
    no_lot: 'sin lote en Estrategias',
    no_history: 'sin reporte histórico',
    missing_rate: 'falta el cambio de divisa',
  };

  const MONTHLY_FROM = '2025-01';
  const percent = new Intl.NumberFormat('es-ES', {style: 'percent', maximumFractionDigits: 2});
  const money = (value, currency) => amount.format(value) + (currency ? ' ' + currency : '');
  const tone = value => (value > 0 ? 'better' : value < 0 ? 'worse' : '');
  const day = value => (value ? new Date(value).toLocaleDateString('es-ES') : '');

  function mount(request) {
    const status = byId('wallet-improve-status');
    const content = byId('wallet-improve-content');

    function renderOmitted(rows) {
      const list = byId('wallet-improve-omitted');
      list.replaceChildren(...rows.map(row => {
        const item = document.createElement('li');
        const reason = REASONS[row.reason] || row.reason;
        item.textContent = row.name + ' — ' + reason + (row.currency ? ' (' + row.currency + ')' : '');
        return item;
      }));
      byId('wallet-improve-omitted-box').hidden = !rows.length;
      byId('wallet-improve-omitted-count').textContent = rows.length;
    }

    // Año × mes, de enero de 2025 al mes del corte; lo que queda detrás del
    // corte va con guion, porque no es un cero sino un mes sin histórico.
    function cell(text, className = '') {
      const element = document.createElement('td');
      element.textContent = text;
      element.className = className;
      return element;
    }

    function renderMonthly(data) {
      const last = String(data.through || '').slice(0, 7);
      const years = [];
      for (let year = Number(MONTHLY_FROM.slice(0, 4)); year <= Number(last.slice(0, 4)); year += 1) years.push(year);
      byId('wallet-improve-monthly').replaceChildren(...years.map(year => {
        const months = data.monthly[String(year)] || {};
        const line = document.createElement('tr');
        const title = document.createElement('th');
        title.scope = 'row';
        title.textContent = year;
        line.append(title);
        let total = 0;
        for (let month = 1; month <= 12; month += 1) {
          const key = year + '-' + String(month).padStart(2, '0');
          const value = Number(months[String(month)] || 0);
          total += value;
          line.append(key > last ? cell('—') : cell(amount.format(value), tone(value)));
        }
        line.append(cell(amount.format(total), tone(total)));
        return line;
      }));
      byId('wallet-improve-monthly-note').textContent = 'Suma de los cierres de cada mes en ' + data.currency
        + ', por fecha de cierre, desde enero de 2025 hasta el corte del ' + day(data.through)
        + (data.through.slice(8) === '01' ? ' (ese último mes, sólo su primer día).' : '.');
    }

    function render(data) {
      const {currency} = data;
      const net = byId('wallet-improve-net');
      net.textContent = money(data.net, currency);
      net.className = data.net > 0 ? 'better' : data.net < 0 ? 'worse' : '';
      byId('wallet-improve-period').textContent = data.start
        ? 'Cierres del ' + day(data.start) + ' al ' + day(data.end) + ' (corte ' + day(data.through) + ')'
        : '';
      byId('wallet-improve-drawdown').textContent = data.drawdown ? '−' + money(data.drawdown, currency) : money(0, currency);
      const deepest = data.valleys[0];
      const share = data.balance > 0 && data.drawdown
        ? percent.format(data.drawdown / data.balance) + ' del balance actual (' + money(data.balance, currency) + ') · '
        : '';
      byId('wallet-improve-drawdown-note').textContent = deepest
        ? share + 'Fondo el ' + day(deepest.trough_at) + (deepest.recovered_at ? ' · recuperado el ' + day(deepest.recovered_at) : ' · sin recuperar')
        : '';
      byId('wallet-improve-count').textContent = data.strategies;
      byId('wallet-improve-count-note').textContent = data.omitted.length
        ? data.omitted.length + ' fuera del cálculo' : 'Todas las de Estrategias';
      renderOmitted(data.omitted);
      renderMonthly(data);
      PortfolioCurveView.renderCurve(byId('wallet-improve-curve'), data.curve, {title: 'Net histórico de la cartera'});
      PortfolioCurveView.mountValleys(byId('wallet-improve-valleys'), data.valleys,
        {breakdown: 'blame', balance: data.balance});
      content.hidden = false;
    }

    // quiet: relectura de fondo; lo que se ve se queda hasta que llega lo nuevo.
    async function load(wallet, isCurrent, quiet = false) {
      if (!wallet) {
        content.hidden = true;
        status.textContent = 'Crea una cartera para ver su histórico.';
        return;
      }
      if (!quiet) {
        content.hidden = true;
        status.textContent = 'Calculando el histórico con los lotes de Estrategias…';
      }
      try {
        const data = await request(path + '?wallet=' + encodeURIComponent(wallet));
        if (!isCurrent()) return;
        status.textContent = data.strategies ? '' : 'Ninguna estrategia tiene a la vez lote y reporte histórico.';
        render(data);
      } catch (failure) {
        if (isCurrent()) status.textContent = failure.message;
      }
    }

    return {load};
  }

  return {mount};
})();
