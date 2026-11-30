// «Qué se está actualizando ahora», dentro de la pantalla y con botón de parar.
//
// La chapa de la cabecera (`live_audit_schedule.js`) ya decía que algo corría,
// pero es una línea de doce píxeles al final de una fila de botones: cabe un
// texto y un porcentaje, no **quién** lo lanzó, desde cuándo, ni un botón. Y lo
// que se ocupa durante horas son las terminales del agente, así que lo que el
// usuario necesita saber en la pantalla dueña del trabajo quién lo lanzó,
// desde cuándo corre y cómo pararlo.
//
// Se monta al principio de `<main>` en las tres pantallas de real, pero cada
// una declara su alcance en `data-process-monitor`: el sondeo diario vive en
// Cuentas en real, la relectura completa en Patrimonio y las auditorías en
// Portafolios activos. La chapa pequeña de la cabecera sí sigue siendo global.
// Comparte con ella `/api/live-audit-activity`; no abre una ruta nueva.
//
// **Parar lo que corre es del agente; parar el proceso es de los dos.** El
// agente corta entre cuentas o entre fases y sale por su camino de siempre,
// que devuelve cada terminal a su cuenta final y reanuda el pipeline que
// pausó; por eso el botón no promete un corte instantáneo y lo dice en su
// título. Pero detrás de lo que corre hay cola del manager —la tanda de
// recuperación y la cita del patrimonio que espera turno—, y ésa entra sola
// en cuanto el agente queda libre: cortar sólo a los agentes soltaba las
// terminales un minuto y volvía a ocuparlas con lo siguiente («detener es
// detener todo el proceso, no sólo los agentes», 2026-11-22). Así que la cola
// es una fila más del panel, con su parada, y se cierra antes que nada.
//
// **El botón es uno y para todo** (corrección del usuario, 2026-11-17). Uno por
// fila obligaba a pulsar tantas veces como cosas hubiera y a decidir una por
// una; lo que se quiere al pulsar es soltar las terminales, y eso es una sola
// decisión. Va en la cabecera del panel y manda la parada a cada agente que
// tenga algo que soltar.
(() => {
  const main = document.querySelector('main');
  if (!main) return;
  const scope = document.body.dataset.processMonitor;

  const LIVE_MS = 2000;
  const QUIET_MS = 30000;
  // Con nada corriendo se pregunta cada treinta segundos, y eso convertía el
  // clic de «Releer ahora» o «Sondear ahora» en medio minuto de pantalla
  // quieta: el usuario no distinguía si había empezado algo (petición del
  // usuario, 2026-11-17). Quien lanza avisa con `live-account-run-requested`
  // y durante el minuto siguiente se pregunta cada dos segundos, hasta que el
  // agente declara el trabajo; en cuanto lo declara manda la cadencia viva.
  const EAGER_MS = 1000;
  const EAGER_FOR_MS = 60000;
  let eagerUntil = 0;
  let timer = 0;
  let requestedUntil = 0;
  let requestedPurpose = 'wealth';
  let requestedTotal = 0;

  const panel = document.createElement('section');
  panel.className = 'process-monitor';
  panel.id = 'process-monitor';
  panel.hidden = true;
  panel.setAttribute('aria-live', 'polite');
  main.insertBefore(panel, main.firstChild);

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>'"]/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
    })[character]);
  }

  function notify(message, error = false) {
    const element = document.querySelector('#toast');
    if (!element) {
      if (error) window.alert(message);
      return;
    }
    element.textContent = message;
    element.className = error ? 'show error' : 'show';
    setTimeout(() => { element.className = ''; }, 4000);
  }

  function since(value) {
    if (!value) return '';
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return '';
    const minutes = Math.max(0, Math.round((Date.now() - parsed.getTime()) / 60000));
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} h ${minutes - hours * 60} min`;
  }

  // --- Las filas -----------------------------------------------------------
  // Una por cosa que ocupa el agente, en el orden en que importa: lo que está
  // dentro de las terminales primero y lo que espera turno al final.

  function auditRows(state) {
    return (state.running || []).map(row => ({
      node: row.node_name,
      title: `Auditoría · ${row.label}`,
      phase: row.status_label,
      percent: Number(row.percent) || 0,
      detail: row.progress_text || '',
      started: row.started_at,
      stop: `/api/nodes/${encodeURIComponent(row.node_id)}`
        + `/live-audits/${encodeURIComponent(row.audit_id)}/stop`,
    }));
  }

  // La tanda de recuperación no está en ningún agente: es la cola del manager,
  // que lanza el siguiente portafolio en cuanto uno termina. Sin esta fila,
  // «Detener» cortaba las dos auditorías abiertas y el manager metía la tercera
  // en la vuelta siguiente, que es lo contrario de parar.
  function queueRows(state) {
    const queue = state.recovery || {};
    const pending = Number(queue.pending) || 0;
    if (!pending) return [];
    const total = Number(queue.total) || 0;
    const done = Number(queue.done) || 0;
    return [{
      node: 'Manager',
      title: `Tanda de recuperación · ${done} de ${total}`,
      phase: 'EN COLA',
      percent: total ? Math.round((done / total) * 100) : 0,
      detail: `Quedan ${pending} sin cerrar, contando lo que corre ahora. El `
        + 'manager lanza el siguiente en cuanto un agente queda libre.',
      started: '',
      stop: '/api/live-audit-scheduler-catch-up/stop',
      queue: true,
    }];
  }

  // El sondeo de la portada y la relectura del patrimonio son la misma tanda
  // en el agente, así que llegan por el mismo sitio; lo que las distingue es
  // quién la pidió, y eso el manager sí lo sabe (`purpose`). Nombrarlas igual
  // dejaba a Patrimonio sin saber si lo que corre es lo suyo o lo de la
  // portada, que lee tres días en vez de la vida entera.
  function snapshotRows(state) {
    return (state.account_snapshots || []).map(row => ({
      node: row.node_name,
      title: row.purpose === 'wealth'
        ? 'Relectura del patrimonio · vida entera de cada cuenta'
        : 'Sondeo de cuentas reales',
      phase: row.status_label,
      percent: Number(row.percent) || 0,
      detail: row.status === 'extracting'
        ? `cuenta ${Math.min(row.done + 1, row.total)} de ${row.total}`
          + (row.progress_text ? ` · ${row.progress_text}` : '')
        : row.progress_text || '',
      started: row.started_at,
      stop: `/api/nodes/${encodeURIComponent(row.node_id)}/live-accounts/snapshot/stop`,
    }));
  }

  // Al soltar las terminales todavía falta bajar, comprobar y archivar cada
  // informe. Esa parte ocurre en el manager y antes era un hueco en blanco
  // entre «el agente terminó» y la campana de «patrimonio actualizado».
  function managerRows(state) {
    return (state.manager_account_processing || []).map(row => ({
      node: 'Manager',
      title: row.purpose === 'wealth'
        ? `Actualizando patrimonio · ${row.node_name}`
        : `Archivando cuentas reales · ${row.node_name}`,
      phase: row.status_label,
      percent: Number(row.percent) || 0,
      detail: row.progress_text || '',
      started: row.started_at,
      stop: '',
    }));
  }

  // Una cita vencida que espera a que el agente quede libre no tiene fase ni
  // porcentaje: lo único que hay que decir es desde cuándo espera y por qué,
  // que es justo lo que no se veía en ninguna pantalla.
  function waitingRows(state) {
    return (state.wealth_waiting || []).map(row => ({
      node: row.node_name,
      title: 'Relectura del patrimonio · esperando al agente',
      phase: 'EN ESPERA',
      percent: 0,
      detail: row.waiting_reason || '',
      started: row.waiting_since,
      stop: `/api/nodes/${encodeURIComponent(row.node_id)}/wealth-snapshot/stop`,
      waiting: true,
      queue: true,
    }));
  }

  function accountRows(state, purpose) {
    const matches = row => purpose === 'wealth'
      ? row.purpose === 'wealth'
      : row.purpose !== 'wealth';
    const scoped = {
      ...state,
      account_snapshots: (state.account_snapshots || []).filter(matches),
      manager_account_processing: (state.manager_account_processing || []).filter(matches),
    };
    const activeAccounts = scoped.account_snapshots.length
      + scoped.manager_account_processing.length;
    if (activeAccounts) requestedUntil = 0;
    return [
      ...requestedRows(activeAccounts),
      ...snapshotRows(scoped), ...managerRows(scoped),
      ...(purpose === 'wealth' ? waitingRows(state) : completionRows(activeAccounts)),
    ];
  }

  function rowsOf(state) {
    if (scope === 'audits') return [...auditRows(state), ...queueRows(state)];
    if (scope === 'wealth') return accountRows(state, 'wealth');
    return accountRows(state, 'accounts');
  }

  function rowMarkup(row) {
    const elapsed = since(row.started);
    const state = row.waiting ? ' waiting' : row.complete ? ' complete' : '';
    return `<article class="process-row${state}">`
      + '<div class="process-head">'
      + `<span class="process-node">${escapeHtml(row.node)}</span>`
      + `<strong>${escapeHtml(row.title)}</strong>`
      + `<span class="process-phase">${escapeHtml(row.phase)}</span>`
      + (elapsed ? `<span class="process-elapsed">${escapeHtml(elapsed)}</span>` : '')
      + '</div>'
      + `<div class="process-bar"><i style="width:${row.percent}%"></i></div>`
      + (row.detail ? `<p class="process-detail">${escapeHtml(row.detail)}</p>` : '')
      + '</article>';
  }

  let current = [];
  let accountRevision;
  let wealthRevision;
  let completionPending = false;
  let completionUntil = 0;
  let completionAt = '';

  function requestedRows(activeAccounts) {
    if (activeAccounts || Date.now() >= requestedUntil) return [];
    const wealth = requestedPurpose === 'wealth';
    return [{
      node: 'Manager',
      title: wealth ? 'Relectura del patrimonio' : 'Sondeo de cuentas reales',
      phase: 'INICIANDO', percent: 0,
      detail: `Petición enviada a ${requestedTotal} agente(s); esperando confirmación.`,
      started: new Date().toISOString(), stop: '',
    }];
  }

  // Lo que se cierra aquí es **siempre** el archivo diario, en cualquiera de
  // las tres pantallas: quien dispara la fila es `account_revision`, que sólo
  // mira las tandas `__daily__` («una relectura de Patrimonio no la cambia»,
  // `live_account_ingest.account_revision`). Una relectura del patrimonio no
  // llega hasta aquí: termina en la fila del manager, que la API publica
  // veinte segundos como TERMINADO. Rotularla «Patrimonio actualizado» decía
  // lo contrario en la pantalla de Cuentas en real, que es justo donde se ve
  // (corrección del usuario, 2026-11-18). El nombre es el mismo que ya pone
  // el manager en `manager_progress_text` al cerrar la tanda.
  function completionRows(activeAccounts) {
    if (activeAccounts) return [];
    if (completionPending) {
      completionPending = false;
      completionUntil = Date.now() + 20000;
      completionAt = new Date().toLocaleTimeString('es-ES');
    }
    if (Date.now() >= completionUntil) return [];
    return [{
      node: 'Manager', title: 'Cuentas en real actualizadas', phase: 'TERMINADO',
      percent: 100,
      detail: `Datos archivados y pantalla actualizada a las ${completionAt}.`,
      started: '', stop: '', complete: true,
    }];
  }

  function notifyAccountRevision(state) {
    const revision = String(state.account_revision || '');
    if (accountRevision !== undefined && revision !== accountRevision) {
      completionPending = true;
      document.dispatchEvent(new CustomEvent('live-account-data-updated', {
        detail: {revision},
      }));
    }
    accountRevision = revision;
    // Patrimonio archiva aparte y tiene su propia revisión. Su relectura no
    // toca `account_revision`, así que sin este aviso la pantalla seguía
    // enseñando lo de antes al terminar (2026-11-30). No enciende la fila de
    // «Cuentas en real actualizadas»: su final ya lo pinta la fila del manager.
    const wealth = String(state.wealth_revision || '');
    if (wealthRevision !== undefined && wealth !== wealthRevision) {
      document.dispatchEvent(new CustomEvent('live-account-wealth-updated', {
        detail: {revision: wealth},
      }));
    }
    wealthRevision = wealth;
  }

  // **Un solo botón, y para todo** (corrección del usuario, 2026-11-17). Un
  // botón por fila obligaba a pulsar tantas veces como cosas hubiera y a
  // decidir una por una, cuando lo que se quiere al pulsar es soltar las
  // terminales. Lo que corre son como mucho dos o tres cosas y todas están
  // ahí por lo mismo, así que la decisión es una.
  function stoppable() {
    return current.filter(row => row.stop);
  }

  function headMarkup() {
    const pending = stoppable().length;
    const finished = current.length && current.every(row => row.complete);
    const activeTitle = scope === 'audits'
      ? 'Auditando portafolios ahora'
      : scope === 'wealth'
        ? 'Actualizando patrimonio ahora'
        : 'Procesando cuentas reales ahora';
    return '<div class="process-monitor-head">'
      + `<h2 class="process-title">${finished ? 'Proceso terminado' : activeTitle}</h2>`
      + (pending
        ? '<button type="button" class="danger process-stop" id="process-stop"'
          + ' title="Para el proceso entero: se cierra la cola del manager y'
          + ' cada agente corta en su primer punto seguro, deja cada terminal'
          + ' en su cuenta y reanuda lo que pausó">Detener'
          + (pending > 1 ? ` (${pending})` : '') + '</button>'
        : '')
      + '</div>';
  }

  function render(state) {
    notifyAccountRevision(state);
    current = rowsOf(state);
    panel.hidden = !current.length;
    if (!current.length) return QUIET_MS;
    panel.innerHTML = headMarkup() + current.map(rowMarkup).join('');
    return LIVE_MS;
  }

  // El diálogo promete sólo lo que va a pasar: con la cola vacía no hay nada
  // que cerrar, y entre un portafolio y el siguiente no hay ninguna terminal
  // que devolver a su cuenta.
  function confirmation(rows) {
    const effects = [];
    if (rows.some(row => row.queue)) {
      effects.push('Se cierra la cola del manager, así que detrás no entra nada nuevo.');
    }
    if (rows.some(row => !row.queue)) {
      effects.push('Cada agente corta en su primer punto seguro, devuelve cada '
        + 'terminal a su cuenta final y reanuda lo que pausó.');
    }
    return '¿Detener todo el proceso?\n\n'
      + rows.map(row => `· ${row.node} — ${row.title}`).join('\n')
      + `\n\n${effects.join(' ')} Lo que ya se leyó se guarda; lo que falte no `
      + 'se reintenta hasta la próxima cita.';
  }

  async function stopOne(row) {
    const response = await fetch(row.stop, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
    });
    const text = await response.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch (_error) { data = {}; }
    if (!response.ok) throw new Error(data.error || response.statusText);
  }

  // De una en una y hasta el final: si un agente no se deja parar, los demás
  // tienen que soltar sus terminales igual, y el aviso dice cuál se quedó.
  //
  // La cola del manager se cierra **primero**: cortar antes al agente le deja
  // al manager justo el hueco en el que lanzar lo siguiente de la tanda.
  async function stopAll(button) {
    const rows = stoppable();
    if (!rows.length || !window.confirm(confirmation(rows))) return;
    button.disabled = true;
    const failed = [];
    const ordered = [...rows.filter(row => row.queue), ...rows.filter(row => !row.queue)];
    for (const row of ordered) {
      try {
        await stopOne(row);
      } catch (error) { failed.push(`${row.node}: ${error.message}`); }
    }
    notify(
      failed.length
        ? `Sin detener — ${failed.join(' | ')}`
        : 'Proceso detenido. La cola no lanza nada más; lo que esté abierto en '
          + 'un agente termina su punto seguro y restaura las terminales.',
      Boolean(failed.length),
    );
    load().catch(() => {});
  }

  async function load() {
    try {
      const response = await fetch('/api/live-audit-activity', {cache: 'no-store'});
      if (!response.ok) throw new Error(response.statusText);
      return render(await response.json());
    } catch (_error) {
      panel.hidden = true;
      return QUIET_MS;
    }
  }

  // Una sola cadena de vueltas: el aviso de lanzamiento cancela la pendiente
  // antes de abrir la suya, que si no quedarían dos preguntando a la vez.
  function schedule(delay) {
    clearTimeout(timer);
    timer = setTimeout(poll, delay === LIVE_MS || Date.now() >= eagerUntil ? delay : EAGER_MS);
  }

  function poll() {
    load().then(schedule);
  }

  document.addEventListener('live-account-run-requested', event => {
    eagerUntil = Date.now() + EAGER_FOR_MS;
    requestedUntil = eagerUntil;
    requestedPurpose = String(event.detail?.purpose || 'wealth');
    requestedTotal = (event.detail?.launched || []).length;
    clearTimeout(timer);
    current = requestedRows(0);
    panel.hidden = false;
    panel.innerHTML = headMarkup() + current.map(rowMarkup).join('');
    poll();
  });

  // El panel se repinta entero en cada vuelta, así que el oyente vive en él y
  // no en el botón: uno puesto al botón moriría con el primer repintado.
  panel.addEventListener('click', event => {
    const button = event.target.closest('#process-stop');
    if (button) stopAll(button);
  });

  poll();
})();
