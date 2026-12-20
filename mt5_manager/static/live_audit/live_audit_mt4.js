// Estrategias de una cartera manual cuyas reales salen de una cuenta MT4.
//
// La cuenta real del uso sigue siendo de donde salen las reales de las demás
// estrategias; esto añade una segunda cuenta, MT4, y una casilla por
// estrategia para decir cuáles operan en ella. El tester no cambia. Sólo lo ven
// las carteras manuales: en un portafolio generado todas las estrategias son
// del mismo agente y de la misma cuenta.
const LiveAuditMt4 = (() => {
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);

  function isManual(row, detail) {
    return Boolean(row?.manual_portfolio || detail?.manual_portfolio);
  }

  function strategyCell(manual, profile, strategy, identity) {
    if (!manual) return '';
    const marked = (profile.mt4_strategies || []).includes(strategy);
    return `<td><label class="check"><input data-strategy-mt4="${escape(strategy)}" type="checkbox"${marked ? ' checked' : ''} aria-label="Reales de ${escape(identity)} desde la cuenta MT4">MT4</label></td>`;
  }

  function strategyHeader(manual) {
    return manual ? '<th>Reales desde</th>' : '';
  }

  function accountMarkup(manual, auditId, profile, credentials, passwordSource) {
    if (!manual) return '';
    const saved = Boolean(credentials.mt4_password_saved);
    const secret = saved ? passwordSource(`profile:${auditId}:mt4`) : '';
    return `<fieldset class="live-audit-account" data-mt4-account>
        <legend>Cuenta MT4 · reales de las estrategias marcadas</legend>
        <label>Login MT4<input data-field="mt4_login" inputmode="numeric" pattern="[0-9]*" maxlength="32" autocomplete="off" value="${escape(profile.mt4_login)}"></label>
        <label>Servidor MT4<input data-field="mt4_server" maxlength="160" autocomplete="off" value="${escape(profile.mt4_server)}"></label>
        <label>Contraseña MT4<input data-field="mt4_password" type="password" maxlength="512" autocomplete="new-password" placeholder="${saved ? 'Guardada · pulsa el ojo para verla' : 'Introduce la contraseña'}"${secret}></label>
        <small class="${saved ? 'saved' : ''}">${saved ? 'Contraseña guardada en este uso' : 'Todavía no guardada'} · la lee la terminal MT4 del agente; el resto de estrategias sigue en la cuenta real.</small>
      </fieldset>`;
  }

  function read(card) {
    const field = name => card.querySelector(`[data-field="${name}"]`);
    const boxes = [...card.querySelectorAll('[data-strategy-mt4]')];
    if (!field('mt4_login')) return {};
    return {
      mt4_strategies: boxes.filter(box => box.checked).map(box => box.dataset.strategyMt4),
      mt4_login: field('mt4_login').value.trim(),
      mt4_server: field('mt4_server').value.trim(),
    };
  }

  // Con alguna estrategia marcada la cuenta MT4 es obligatoria; sin ninguna,
  // el bloque sobra y no debe impedir guardar.
  function updateControls(card, saved) {
    const account = card.querySelector('[data-mt4-account]');
    if (!account) return;
    const used = [...card.querySelectorAll('[data-strategy-mt4]')].some(box => box.checked);
    account.hidden = !used;
    card.querySelector('[data-field="mt4_login"]').required = used;
    card.querySelector('[data-field="mt4_server"]').required = used;
    card.querySelector('[data-field="mt4_password"]').required = used && !saved;
  }

  return {isManual, strategyCell, strategyHeader, accountMarkup, read, updateControls};
})();
