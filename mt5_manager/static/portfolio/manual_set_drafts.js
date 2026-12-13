const ManualSetDrafts = (() => {
  const defaultExpert = 'Ultimate_Breakout_EA_WSC_V6.0.ex5';
  const timeframes = ['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M10', 'M12', 'M15', 'M20', 'M30', 'H1', 'H2', 'H3', 'H4', 'H6', 'H8', 'H12', 'D1', 'W1', 'MN1'];
  const escape = value => String(value ?? '').replace(/[&<>'"]/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
  })[char]);

  function decodeSet(buffer) {
    const bytes = new Uint8Array(buffer);
    if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes);
    if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder('utf-16be').decode(bytes);
    const text = new TextDecoder('utf-8').decode(bytes);
    return text.includes('\uFFFD') ? new TextDecoder('windows-1252').decode(bytes) : text;
  }

  function setValue(text, names) {
    const values = new Map();
    for (const line of text.split(/\r?\n/)) {
      const match = line.match(/^\s*([^;#=][^=]*)=(.*)$/);
      if (match) values.set(match[1].trim().toLowerCase(), match[2].split('||', 1)[0].trim());
    }
    return names.map(name => values.get(name)).find(Boolean) || '';
  }

  async function readDraft(file) {
    const buffer = await file.arrayBuffer();
    const text = decodeSet(buffer);
    const declared = setValue(text, ['timeframe', 'period']);
    const inferred = file.name.match(/(MN1|M(?:30|20|15|12|10|[1-6])|H(?:12|[1-468])|D1|W1)(?=[^a-z0-9]|$)/i);
    const timeframe = (declared || inferred?.[1] || '').toUpperCase();
    return {
      file, buffer, text, name: file.webkitRelativePath || file.name, expert: '',
      symbol: setValue(text, ['forcesymbol', 'symbol']), timeframe,
      lot: setValue(text, ['startlots', 'fixedlot', 'fixedlots', 'lots', 'lot', 'lotsize']),
    };
  }

  async function loadDefaults(nodeId) {
    const response = await fetch(`/api/nodes/${encodeURIComponent(nodeId)}/portfolio-manager/manual-defaults`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({scope: 'full_history'}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    return data;
  }

  function options(values, selected) {
    return values.map(value => `<option value="${escape(value)}"${value === selected ? ' selected' : ''}>${escape(value.replace(/\.ex5$/i, ''))}</option>`).join('');
  }

  function fieldsMarkup(draft, index, experts, requireTarget) {
    const field = name => `data-set-index="${index}" data-set-field="${name}"`;
    const market = Boolean(draft.expert);
    const targetRequired = market || requireTarget;
    return `<article class="manual-set-card">
      <strong title="${escape(draft.name)}">${escape(draft.file.name)}</strong>
      <label>Bot<select ${field('expert')}><option value="">${defaultExpert}</option>${options(experts, draft.expert)}</select></label>
      <label>Símbolo<input ${field('symbol')} value="${escape(draft.symbol)}" placeholder="Ej.: XAUUSD" ${targetRequired ? 'required' : ''}></label>
      <label>Temporalidad<select ${field('timeframe')} ${targetRequired ? 'required' : ''}><option value="">Selecciona…</option>${options(timeframes, draft.timeframe)}</select></label>
      ${market ? `<label>Lote fijo del set<input ${field('lot')} type="number" step="any" min="0" required value="${escape(draft.lot)}"></label>`
        : `<span class="manual-set-lot">Lote origen: ${escape(draft.lot || '0,01')} · histórico OHLC: 0,01${draft.importedTimeframe ? ' · temporalidad importada' : ''}</span>`}
    </article>`;
  }

  function updateDraft(drafts, input) {
    const draft = drafts[Number(input.dataset.setIndex)];
    const field = input.dataset.setField;
    if (!draft || !['symbol', 'timeframe', 'lot', 'expert'].includes(field)) return false;
    draft[field] = field === 'symbol' && !draft.expert ? input.value.trim().toUpperCase() : input.value.trim();
    if (field === 'symbol' || field === 'timeframe') draft.targetEdited = true;
    return field === 'expert';
  }

  function updateSetField(text, key, value) {
    const pattern = new RegExp(`^(\\s*${key}\\s*=)[^|\\r\\n]*`, 'im');
    return pattern.test(text) ? text.replace(pattern, (_, prefix) => prefix + value) : text + `\r\n${key}=${value}\r\n`;
  }

  function utf16(text) {
    const buffer = new Uint16Array(text.length + 1);
    buffer[0] = 0xfeff;
    for (let index = 0; index < text.length; index += 1) buffer[index + 1] = text.charCodeAt(index);
    return buffer.buffer;
  }

  function base64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = '';
    for (let index = 0; index < bytes.length; index += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
    }
    return btoa(binary);
  }

  function uploadedSet(draft, requireTarget) {
    const {name, buffer, expert, symbol, timeframe, lot} = draft;
    if (expert) {
      if (!symbol || !timeframe || !(Number(lot) > 0)) throw new Error(`${name}: indica símbolo, temporalidad y lote fijo del set.`);
      return {name, content: base64(buffer), expert, symbol, timeframe, lot};
    }
    if (!requireTarget && !draft.targetEdited) return {name, content: base64(buffer)};
    let text = draft.text;
    if (symbol) text = updateSetField(text, 'ForceSymbol', symbol);
    if (timeframe) text = updateSetField(text, 'TimeFrame', timeframe);
    return {name, content: base64(utf16(text))};
  }

  function setHistoryMode(principalOnly) {
    const multiterminal = document.querySelector('#manual-use-multiterminal');
    multiterminal.disabled = principalOnly;
    multiterminal.closest('label').hidden = principalOnly;
    document.querySelector('#manual-principal-only').hidden = !principalOnly;
  }

  function useMultiterminal() {
    const input = document.querySelector('#manual-use-multiterminal');
    return !input.disabled && input.checked;
  }

  return {defaultExpert, readDraft, loadDefaults, fieldsMarkup, updateDraft, uploadedSet, setHistoryMode, useMultiterminal};
})();
