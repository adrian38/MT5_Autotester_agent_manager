// DD histórico a 0,01 lotes de un miembro de portafolio UBS.
//
// Es el drawdown máximo de equity del reporte MT5 (peor tramo: Base, Robustez
// o Final Tick), no el valle de los cierres. `max_equity_dd_001` va por
// unidad, y la unidad es el lote mínimo del símbolo: 0,01 en EURUSD pero 0,10
// en el US30 de ICTrading (2 unidades = 0,20). Por eso se pasa a 0,01 con
// `lote / unidades`. Misma cuenta que Carteras (`live_account_wallet_lots`).
window.historicalDd001 = member => {
  const drawdown = Number(member?.max_equity_dd_001);
  if (!Number.isFinite(drawdown) || drawdown <= 0) return null;
  const units = Number(member.units);
  const lot = Number(member.lot);
  const unitLot = units > 0 && lot > 0 ? lot / units : 0.01;
  return drawdown * 0.01 / unitLot;
};

window.historicalDdCell = member => {
  const value = window.historicalDd001(member);
  if (value == null) return '<td title="Sin DD máximo de equity guardado">—</td>';
  const text = value.toLocaleString('es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  return `<td title="DD máximo de equity del reporte, a 0,01 lotes">${text}</td>`;
};
