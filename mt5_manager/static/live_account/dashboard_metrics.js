(function exposeDashboardMetrics(root) {
  const reproduction = root.LiveAuditReproduction
    || (typeof require !== 'undefined' ? require('./live_audit_reproduction.js') : null);

  function comparisonRows(result) {
    return reproduction.comparisonRows(result?.comparison_detail || {});
  }

  function unaccountedRows(result) {
    return reproduction.unaccountedRows(result?.comparison_detail || {});
  }

  function attributionState(row) {
    if (!row.attribution) return 'pending';
    return row.attribution.excluded ? 'excluded' : 'attributed';
  }

  function trade(row) {
    return {close_time: row?.close_time || '', profit: Number(row?.profit || 0)};
  }

  function profit(trades) {
    return trades.reduce((total, item) => total + Number(item.profit || 0), 0);
  }

  function drawdown(trades) {
    let balance = 0;
    let peak = 0;
    let maximum = 0;
    [...trades].filter(item => item.close_time).sort((left, right) => (
      new Date(left.close_time) - new Date(right.close_time)
    )).forEach(item => {
      balance += Number(item.profit || 0);
      peak = Math.max(peak, balance);
      maximum = Math.max(maximum, peak - balance);
    });
    return maximum;
  }

  function strategyQuality(result) {
    return new Map((result?.comparison_detail?.strategy_summary || []).map(row => [
      String(row.strategy), {pct: row.history_quality_pct, ok: row.quality_ok},
    ]));
  }

  function strategyGroups(result) {
    const quality = strategyQuality(result);
    return reproduction.strategyGroups(result?.comparison_detail || {}).map(group => ({
      ...group, quality: quality.get(group.strategy) || null,
    }));
  }

  function pendingRealTrades(result) {
    return unaccountedRows(result).filter(row => (
      attributionState(row) === 'pending' && row.status !== 'discarded'
    )).map(row => trade(row.real));
  }

  // Las reales de la última auditoría que no acabaron en ninguna estrategia:
  // ni emparejadas, ni atribuidas en el Excel, ni declaradas ajenas. Aquí sí
  // entran las que el filtro de lote apartó antes de comparar, al revés que
  // `pendingRealTrades`, que las excluye porque tampoco suman en la curva
  // Real: son trabajo pendiente igual, y además son las que un tramo de lote
  // declarado recupera de golpe.
  function unlinkedReals(result) {
    return unaccountedRows(result).filter(row => attributionState(row) === 'pending').length;
  }

  // El mismo corte visto desde el otro lado: lo que el tester cerró y la
  // cuenta no ejecutó. No es el mismo hecho que el de arriba —una real sin
  // dueño y una operación que nunca se abrió son problemas distintos—, así
  // que se cuentan aparte en vez de sumarse.
  //
  // Dos formas de sacarlas de aquí, porque son dos afirmaciones distintas:
  // validar la estrategia en `Demo contra real` dice «ya miré sus números» y
  // se lleva todas las suyas de golpe; validar la fila dice «ya miré esta
  // operación». La segunda hacía falta porque la primera es demasiado gruesa:
  // en `audit-109` de AXI, trece estrategias validadas callan veintidós de sus
  // veintitrés filas SIN REAL, y lo que las calló fue el veredicto de la
  // estrategia, no que nadie las haya mirado.
  function unlinkedTester(result, reviewed, validatedRows) {
    return reproduction.unpairedTester(result).filter(row => (
      !reviewed.has(String(row.strategy || row.tester?.strategy || 'Sin estrategia'))
      && !reproduction.unpairedAnswered(validatedRows, row)
    )).length;
  }

  function flaggedStrategies(groups, overrides) {
    return groups.map(group => {
      const numbers = reproduction.numbers(group, overrides);
      const [verdict, tone] = reproduction.verdict(numbers);
      return {
        ...group, demo_profit: numbers.demo, real_profit: numbers.real,
        verdict, tone, shortfall_pct: numbers.pct,
        few: reproduction.fewTrades(numbers), numbers,
      };
    }).filter(row => ['AVISO', 'NO REPRODUCE'].includes(row.verdict)).sort((left, right) => (
      reproduction.compare(left.numbers, right.numbers)
    ));
  }

  // Excluir una estrategia en UBS la saca de las listas de esta portada: ya no
  // hay nada que decidir sobre ella. Los importes no cambian —ese dinero se
  // movió— y Auditoría y Análisis la siguen enseñando en rojo con su fecha.
  function withoutExcluded(rows, excluded) {
    const gone = new Set((excluded || []).map(String));
    return rows.filter(row => !gone.has(String(row.strategy)));
  }

  // «¿Y en todas las auditorías que llevamos?», la tabla histórica de
  // Análisis, tal cual: aquí no se calcula nada. Lo resuelve entero
  // `LiveAuditHistoryVerdicts`, el mismo módulo que pinta esa tabla, porque
  // cuando cada pantalla hacía sus cuentas la tarjeta marcaba «NO REPRODUCE»
  // tres EURUSD que la tabla daba por buenos.
  //
  // Lo validado en el periodo no la toca: esa casilla dice «ya miré esta
  // semana» y la serie contesta otra pregunta, así que la tabla del histórico
  // tiene su propia casilla y su propio campo (`reviews` aquí). Lo validado en
  // la serie sale de la lista con la misma regla de siempre: vuelve en cuanto
  // el veredicto acumulado empeora.
  function summarizeHistory(result, series, overrides = {}, reviews = {}, excluded = []) {
    const executions = series?.executions || [];
    if (!executions.length || !root.LiveAuditHistoryVerdicts) {
      return {flagged: [], audits: 0, reviewed: 0};
    }
    const resolved = root.LiveAuditHistoryVerdicts.summary(executions, {
      retained: root.LiveAuditHistoryVerdicts.retainedOf(result?.comparison_detail || {}),
      overrides,
    });
    const marked = withoutExcluded(resolved.ranked, excluded).filter(row => (
      root.LiveAuditHistoryVerdicts.FLAGGED.includes(row.verdict)
    ));
    const pending = marked.filter(row => !reproduction.reviewed(
      reviews, row.strategy, row.verdict, row.shortfall_pct,
    ));
    return {
      ...resolved.metrics,
      flagged: pending,
      reviewed: marked.length - pending.length,
      audits: Number(series.audits || executions.length),
    };
  }

  function summarize(result, overrides = {}, reviews = {}, unpairedReviews = {}, excluded = []) {
    if (!comparisonRows(result).length) {
      return {comparable: false, flagged: [], reviewed: 0};
    }
    const groups = strategyGroups(result);
    const demo = groups.flatMap(group => (
      reproduction.sideSeries(group.demo, group.strategy, 'demo', overrides)
    )).filter(row => !row.pending_real);
    const real = [
      ...groups.flatMap(group => reproduction.sideSeries(
        [...group.real, ...group.attributed], group.strategy, 'real', overrides,
      )),
      ...pendingRealTrades(result),
    ];
    // Esta portada es la lista de lo que queda por mirar, así que lo que el
    // usuario ya validó en Análisis sale de `flagged` y sólo deja su recuento:
    // esconderlo sin decir cuántos son convertiría «SIN AVISOS» en una
    // afirmación más fuerte de lo que es.
    const marked = flaggedStrategies(withoutExcluded(groups, excluded), overrides);
    const pending = marked.filter(row => !reproduction.reviewed(
      reviews, row.strategy, row.verdict, row.shortfall_pct,
    ));
    const accepted = new Set(marked.filter(row => !pending.includes(row)).map(
      row => row.strategy,
    ).concat((excluded || []).map(String)));
    return {
      comparable: true,
      currency: result.account?.currency || 'EUR',
      demo_profit: profit(demo), real_profit: profit(real),
      demo_drawdown: drawdown(demo), real_drawdown: drawdown(real),
      flagged: pending, reviewed: marked.length - pending.length,
      unlinked_real: unlinkedReals(result),
      unlinked_tester: unlinkedTester(result, accepted, unpairedReviews),
    };
  }

  const api = {summarize, summarizeHistory};
  root.LiveDashboardMetrics = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
}(typeof window !== 'undefined' ? window : globalThis));
