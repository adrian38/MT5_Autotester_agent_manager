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

  const money = (value, currency) => amount.format(value) + (currency ? ' ' + currency : '');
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
      byId('wallet-improve-drawdown-note').textContent = deepest
        ? 'Fondo el ' + day(deepest.trough_at) + (deepest.recovered_at ? ' · recuperado el ' + day(deepest.recovered_at) : ' · sin recuperar')
        : '';
      byId('wallet-improve-count').textContent = data.strategies;
      byId('wallet-improve-count-note').textContent = data.omitted.length
        ? data.omitted.length + ' fuera del cálculo' : 'Todas las de Estrategias';
      renderOmitted(data.omitted);
      PortfolioCurveView.renderCurve(byId('wallet-improve-curve'), data.curve, {title: 'Net histórico de la cartera'});
      PortfolioCurveView.mountValleys(byId('wallet-improve-valleys'), data.valleys, {breakdown: 'blame'});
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
