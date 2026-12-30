'use strict';

const sources = {manual: 'Manual', kubernetes: 'Kubernetes', dhcp: 'DHCP', registry: 'ExternalDNS', dynamic: 'Dinámico'};
// Each server keeps its own list of zones. Some names are in both.
const servers = {internal: {path: '/api/dns', label: 'PowerDNS'}, public: {path: '/api/public-dns', label: 'he.net'}};
const valueHints = {
  A: 'Una dirección IPv4 por línea.', AAAA: 'Una dirección IPv6 por línea.',
  CNAME: 'Un solo destino, por ejemplo nas.example.com.', ALIAS: 'Un solo destino. Sirve también para la raíz de la zona.', PTR: 'El nombre completo del equipo.',
  MX: 'Prioridad y servidor, uno por línea: 10 mail.example.com', NS: 'Un servidor de nombres por línea.',
  SRV: 'Prioridad, peso, puerto y destino: 0 1 443 mail.example.com',
  TXT: 'Un texto por línea. ArenaScope añade las comillas.', CAA: '0 issue "letsencrypt.org"',
};
const recordDialog = $('#recordDialog');
const draftKey = 'nexo.dnsDraft';
let dnsTab = 'internal', dnsServer = servers.internal, dnsBlocked = [];
let dnsZone, dnsLoading, editedRecord, deletingRecord, savingRecord, dnsOpening;

const relativeName = name => name === dnsZone.name ? '@' : name.slice(0, -dnsZone.name.length - 1);

async function dnsRequest(server, path, body) {
  const response = await fetch(server.path + path, {
    // he.net needs several pages for each change
    signal: AbortSignal.timeout(server === servers.public ? 90000 : 20000),
    ...(body && {method: 'POST', body: JSON.stringify(body),
      headers: {'Content-Type': 'application/json', 'X-Nexo-Confirm': 'dns'}}),
  });
  const result = await response.json().catch(() => ({}));
  if (response.ok) return result;
  throw Object.assign(new Error(result.error || 'No se pudo completar la petición.'), {status: response.status});
}
const dnsMessage = error => error.status ? error.message : 'Sin comunicación con ArenaScope.';

function signInAgain() {
  location.assign('/oidc/authenticate/?next=' + encodeURIComponent(location.pathname + location.search));
}

async function openDns(name) {
  if (dnsServer === servers.internal && $('[data-dns=internal]').hidden) {
    dnsServer = servers.public;
    markTab('public');
  }
  const server = dnsServer;
  name ??= new URL(location.href).searchParams.get('zona') || dnsZone?.name;
  if (!server.zones) {
    $('#dnsState').textContent = `Consultando ${server.label}…`;
    try {
      const {zones, types, ttls, blocked} = await dnsRequest(server, '');
      Object.assign(server, {zones, types, ttls});
      if (server === servers.internal) {
        dnsBlocked = blocked;
        renderBlocked();
      }
    } catch (error) {
      if (server !== dnsServer) return;
      if (error.status === 401) return signInAgain();
      $('#dnsState').textContent = dnsMessage(error);
      return;
    }
    if (server !== dnsServer) return;
  }
  if ($('#fieldType').dataset.server !== server.label) {
    $('#fieldType').dataset.server = server.label;
    $('#recordType').replaceChildren(new Option('Todos los tipos', ''), ...server.types.map(type => new Option(type, type)));
    $('#fieldType').replaceChildren(...server.types.map(type => new Option(type, type)));
    $('#ttlOptions').replaceChildren(...server.ttls.map(ttl => new Option(ttl, ttl)));
  }
  const zone = server.zones.find(item => item.name === name) || server.zones[0];
  if (zone) await loadZone(zone.name);
  else $('#dnsState').textContent = server.label + ' no tiene zonas';
}

async function loadZone(name, fresh) {
  const server = dnsServer;
  const loading = dnsLoading = {name};
  if (dnsZone?.name !== name) {
    dnsZone = null;
    $('#recordSearch').value = $('#recordType').value = $('#recordSource').value = '';
  }
  renderZones();
  renderRecords();
  $('#dnsState').textContent = `Consultando ${server.label}…`;
  try {
    const zone = await dnsRequest(server, '/' + encodeURIComponent(name) + (fresh ? '?fresh' : ''));
    if (dnsLoading !== loading) return;
    dnsZone = zone;
    if (view === 'dns') setDnsUrl(name);
    renderRecords();
  } catch (error) {
    if (dnsLoading !== loading) return;
    if (error.status === 401) return signInAgain();
    dnsZone = null;
    renderRecords();
    $('#dnsState').textContent = dnsMessage(error);
  }
}

function setDnsUrl(zone) {
  const url = new URL(location.href);
  if (zone) url.searchParams.set('zona', zone);
  else url.searchParams.delete('zona');
  if (dnsServer === servers.public) url.searchParams.set('dns', 'publica');
  else url.searchParams.delete('dns');
  history.replaceState(null, '', url);
}

function renderBlocked() {
  const term = $('#blockedSearch').value.trim().toLowerCase();
  const found = dnsBlocked.filter(name => name.includes(term));
  $('#blockedCount').textContent = dnsBlocked.length;
  $('#blockedList').innerHTML = found.map(name => `<li>${escapeHTML(name)}</li>`).join('')
    || `<li class="empty">${dnsBlocked.length ? 'Sin coincidencias' : 'No hay dominios bloqueados'}</li>`;
}

function markTab(tab) {
  dnsTab = tab;
  all('[data-dns]').forEach(button => button.setAttribute('aria-pressed', button.dataset.dns === tab));
  $('.dnsBrowser').hidden = tab === 'blocked';
  $('#dnsBlocked').hidden = tab !== 'blocked';
}

function showTab(tab) {
  markTab(tab);
  const server = servers[tab] ?? servers.internal;
  if (server === dnsServer) {
    if (dnsZone) renderRecords();
    return;
  }
  dnsServer = server;
  dnsZone = dnsLoading = null;
  setDnsUrl();
  renderZones();
  renderRecords();
  return openDns();
}

function renderZones() {
  const term = $('#zoneSearch').value.trim().toLowerCase();
  $('#zoneList').innerHTML = !dnsServer.zones ? '' : dnsServer.zones.filter(zone => zone.name.includes(term)).map(zone =>
    `<button data-zone="${escapeHTML(zone.name)}" class="${zone.name === dnsLoading?.name ? 'active' : ''}" aria-pressed="${zone.name === dnsLoading?.name}">
      <span>${escapeHTML(zone.name)}</span>${zone.editable ? '' : tag('Copia')}</button>`).join('') || '<p>Sin coincidencias</p>';
}

function renderRecords() {
  $('#zoneName').textContent = dnsLoading?.name ?? '';
  $('#newRecord').hidden = !dnsZone?.editable;
  if (!dnsZone) return $('#recordList').replaceChildren();
  const term = $('#recordSearch').value.trim().toLowerCase();
  const type = $('#recordType').value, source = $('#recordSource').value;
  const visible = dnsZone.records.filter(record => source ? record.source === source : record.source !== 'registry');
  const rows = visible.filter(record => (!type || record.type === type)
    && (record.name + ' ' + record.values.map(value => value.content).join(' ')).toLowerCase().includes(term));
  $('#dnsState').textContent = dnsTab === 'blocked' ? 'Solo lectura · PowerDNS' : `${rows.length} de ${visible.length} registros · ${dnsServer.label}${dnsZone.editable ? '' : ' · Solo lectura'}`;
  $('#recordList').innerHTML = rows.length ? `<div role="table" aria-labelledby="zoneName">
    <div role="row" class="recordHeader">
      <span role="columnheader">Nombre</span><span role="columnheader">Tipo</span><span role="columnheader">Valor</span>
      <span role="columnheader">TTL</span><span role="columnheader">Origen</span><span role="columnheader" class="srOnly">Acciones</span>
    </div>
    ${rows.map(record => {
      const label = escapeHTML(record.type + ' de ' + record.name);
      return `<div role="row" data-record="${dnsZone.records.indexOf(record)}">
        <div role="cell" class="recordName" title="${escapeHTML(record.name)}">${escapeHTML(relativeName(record.name))}</div>
        <div role="cell" class="recordType ${escapeHTML(record.type)}">${tag(record.type)}</div>
        <div role="cell" class="recordValues">${record.values.map(value => `<span class="${value.disabled ? 'disabled' : ''}" title="${escapeHTML(value.content)}${value.disabled ? ' · Desactivado' : ''}">${escapeHTML(value.content)}</span>`).join('')}</div>
        <div role="cell" class="recordTtl"><span aria-hidden="true">TTL </span>${record.ttl}</div>
        <div role="cell" class="recordSource"><span class="source ${record.source}" title="${escapeHTML(record.detail)}"><svg aria-hidden="true"><use href="#source-${record.source}"/></svg>${sources[record.source]}</span></div>
        <div role="cell" class="recordActions">${record.editable ? `<button class="square" data-action="edit" aria-label="Editar ${label}" title="Editar ${label}"><svg aria-hidden="true"><use href="#pencil"/></svg><span class="srOnly">Editar</span></button>
          <button class="square" data-action="delete" aria-label="Eliminar ${label}" title="Eliminar ${label}"><svg aria-hidden="true"><use href="#trash"/></svg><span class="srOnly">Eliminar</span></button>` : ''}</div>
      </div>`;
    }).join('')}</div>` : '<p>Sin coincidencias</p>';
}

function sourceWarning(record, deleting) {
  if (record?.source === 'kubernetes') return deleting
    ? `Lo creó ExternalDNS para ${record.detail || 'un recurso de Kubernetes'}. Si ese recurso sigue existiendo, volverá a crearlo en unos minutos.`
    : `Lo gestiona ExternalDNS desde ${record.detail || 'un recurso de Kubernetes'}. Puede deshacer el cambio en unos minutos.`;
  if (record?.source === 'dhcp') return 'Lo gestiona el DHCP del MikroTik, que puede volver a escribirlo cuando el equipo renueve su dirección.';
  return '';
}

function showRecordError(text) {
  $('#recordError').textContent = text;
  $('#recordError').hidden = !text;
}

function typeHint() {
  $('#valuesHint').textContent = valueHints[$('#fieldType').value];
}

// Without a record it creates one. A draft restores the form after signing in.
function openRecord(record, deleting = false, draft) {
  editedRecord = record;
  deletingRecord = deleting;
  const warning = sourceWarning(record, deleting);
  $('#recordTitle').textContent = deleting ? `Eliminar ${record.type} de ${record.name}` : record ? 'Editar registro' : 'Nuevo registro';
  $('#recordWarning').textContent = warning || (deleting ? 'El nombre dejará de resolverse cuando caduque en las cachés.' : '');
  $('#recordWarning').hidden = !$('#recordWarning').textContent;
  $('#recordFields').hidden = deleting;
  $('#recordFields').disabled = deleting;
  $('#fieldZone').textContent = '.' + dnsZone.name;
  $('#fieldName').value = draft?.name ?? (record ? relativeName(record.name) : '');
  $('#fieldType').value = draft?.type ?? record?.type ?? (dnsZone.name.endsWith('.arpa') ? 'PTR' : 'A');
  $('#fieldName').disabled = $('#fieldType').disabled = !!record;
  $('#fieldTtl').value = draft?.ttl ?? record?.ttl ?? 300;
  $('#fieldValues').value = draft?.values ?? record?.values.map(value => value.content).join('\n') ?? '';
  $('#saveRecord').textContent = deleting ? 'Eliminar registro' : 'Guardar';
  recordDialog.classList.toggle('deleting', deleting);
  typeHint();
  showRecordError('');
  recordDialog.showModal();
}

async function saveRecord() {
  if (savingRecord) return;
  const zone = dnsZone.name, server = dnsServer;
  const lines = $('#fieldValues').value.split('\n').map(line => line.trim()).filter(Boolean);
  if (!deletingRecord && !lines.length) return showRecordError('Falta un valor.');
  const old = editedRecord?.values;
  const body = {
    name: editedRecord ? editedRecord.name : $('#fieldName').value,
    type: $('#fieldType').value,
    ttl: deletingRecord ? editedRecord.ttl || 1 : Number($('#fieldTtl').value),
    // The form has no switch for a disabled value: it stays as it was
    values: deletingRecord ? [] : lines.map(content => ({content, disabled: !!old?.find(value => value.content === content)?.disabled})),
    previous: editedRecord ? {ttl: editedRecord.ttl, values: old} : null,
  };
  savingRecord = true;
  $('#saveRecord').disabled = $('#cancelRecord').disabled = true;
  showRecordError('');
  $('#saveRecord').textContent = deletingRecord ? 'Eliminando…' : 'Guardando…';
  try {
    await dnsRequest(server, '/' + encodeURIComponent(zone), body);
    recordDialog.close();
    await loadZone(zone);
  } catch (error) {
    if (error.status === 401) {
      try {
        sessionStorage.setItem(draftKey, JSON.stringify({zone, server: server.label, deleting: deletingRecord, record: editedRecord,
          form: {name: $('#fieldName').value, type: $('#fieldType').value, ttl: $('#fieldTtl').value, values: $('#fieldValues').value}}));
      } catch { /* The form is lost, nothing else. */ }
      return signInAgain();
    }
    showRecordError(error.status ? error.message : 'No se sabe si el cambio se ha guardado. Actualiza la zona para ver su estado.');
  } finally {
    savingRecord = false;
    $('#saveRecord').textContent = deletingRecord ? 'Eliminar registro' : 'Guardar';
    $('#saveRecord').disabled = $('#cancelRecord').disabled = false;
  }
}

function restoreDraft() {
  let draft;
  try {
    draft = JSON.parse(sessionStorage.getItem(draftKey));
    sessionStorage.removeItem(draftKey);
  } catch { /* Nothing to restore. */ }
  if (draft && dnsServer.label === draft.server && dnsZone?.name === draft.zone) openRecord(draft.record, draft.deleting, draft.form);
}

all('[data-dns]').forEach(button => button.onclick = () => showTab(button.dataset.dns));
$('#blockedSearch').oninput = renderBlocked;
$('#zoneSearch').oninput = renderZones;
$('#zoneList').onclick = event => {
  const button = event.target.closest('[data-zone]');
  if (button) loadZone(button.dataset.zone);
};
$('#recordSearch').oninput = $('#recordType').onchange = $('#recordSource').onchange = () => dnsZone && renderRecords();
$('#recordList').onclick = event => {
  const button = event.target.closest('[data-action]');
  if (!button) return;
  openRecord(dnsZone.records[button.closest('[data-record]').dataset.record], button.dataset.action === 'delete');
};
$('#newRecord').onclick = () => openRecord();
$('#fieldType').onchange = typeHint;
$('#recordForm').onsubmit = event => { event.preventDefault(); saveRecord(); };
$('#cancelRecord').onclick = () => recordDialog.close();
recordDialog.oncancel = event => { if (savingRecord) event.preventDefault(); };
// The button in the header also reloads the zone. An open form keeps its data.
$('#refreshButton').addEventListener('click', () => {
  if (view !== 'dns' || recordDialog.open) return;
  if (dnsTab === 'blocked') dnsServer.zones = null;
  dnsZone && dnsServer.zones ? loadZone(dnsZone.name, true) : openDns();
});

if (new URL(location.href).searchParams.get('vista') === 'dns') {
  if (new URL(location.href).searchParams.get('dns') === 'publica') {
    dnsServer = servers.public;
    markTab('public');
  }
  setView('dns');
  dnsOpening.then(restoreDraft);
}
