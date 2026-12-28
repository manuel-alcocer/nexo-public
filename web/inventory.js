'use strict';

let inventory, resourceList, loadingInventory;
let view = 'map';
const chosen = {services: '', routes: ''};
const isCatalog = () => view === 'services' || view === 'routes';
const serviceID = item => item.namespace + '/' + item.name;
const routeID = item => item.kind + '/' + serviceID(item);
const escapeHTML = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
const tag = (text, cls='') => `<span class="tag ${cls}">${escapeHTML(text)}</span>`;

function setView(next, id, entry) {
  view = next;
  const url = new URL(location.href);
  if (view !== 'dns') ['zona', 'dns'].forEach(name => url.searchParams.delete(name));
  if (view === 'dns') url.searchParams.set('vista', 'dns');
  else if (isCatalog()) url.searchParams.set('vista', view === 'routes' ? 'ingress' : 'servicios');
  else url.searchParams.delete('vista');
  history.replaceState(null, '', url);
  all('[data-view]').forEach(b => b.setAttribute('aria-pressed', b.dataset.view === view));
  $('#inventory').hidden = !isCatalog();
  closeChart();
  expand(false);
  if (!guest) $('#dns').hidden = view !== 'dns';
  $('#overview').hidden = isCatalog() || view === 'dns';
  $('#map').hidden = $('.actions').hidden = view !== 'map';
  $('#table').hidden = view !== 'table';
  $('#overview h1').hidden = view !== 'table';
  if (isCatalog()) {
    $('#invTitle').textContent = view === 'routes' ? 'Ingress y rutas' : 'Servicios';
    if (id) chosen[view] = id;
    $('#search').value = '';
    $('#filter').replaceChildren();
    $('#namespace').replaceChildren();
    renderInventory(entry);
    if (id) revealSelection();
    else { window.scrollTo(0,0); $('#results .active')?.scrollIntoView({block:'nearest'}); }
  } else {
    window.scrollTo(0,0);
    if (view === 'map') drawLinks();
    if (view === 'dns') dnsOpening = openDns();
  }
}

function revealSelection() {
  $('#results .active')?.scrollIntoView({block: 'nearest'});
  if (compact.matches) $('#inspector').scrollIntoView({block:'start'});
}

function indexResources() {
  const {services, routes} = inventory;
  const incoming = {};
  const records = routes.map(route => {
    const id = routeID(route);
    const targets = new Set(route.rules.filter(r => r.kind === 'Service').map(serviceID));
    for (const key of targets) (incoming[key] ??= []).push(route);
    const first = route.rules[0]?.match || route.name;
    return {id, item: route, title: first, subtitle: serviceID(route), badge: route.kind === 'Ingress' ? route.rules.length : route.kind.replace('IngressRoute','') || 'CRD',
      search: [id, ...route.entries, ...route.rules.flatMap(r => [r.match,r.path,r.name,r.middleware]),
        ...[...targets].map(key => JSON.stringify(services[key]))].join(' ').toLowerCase()};
  });
  const list = Object.entries(services).map(([id,svc]) => {
    svc.incoming = incoming[id] || [];
    return {id, item: svc, title: svc.name, subtitle: svc.namespace + ' · ' + svc.type,
      badge: svc.type === 'ExternalName' ? 'DNS' : svc.endpoints.filter(ep => ep.ready !== false).length + '/' + svc.endpoints.length,
      search: (id + ' ' + JSON.stringify(svc)).toLowerCase()};
  });
  const sort = (a,b) => a.title.localeCompare(b.title,'es') || a.id.localeCompare(b.id);
  resourceList = {routes: records.sort(sort), services: list.sort(sort)};
  $('#nr').textContent = records.length;
  $('#ns').textContent = list.length;
}

function populate(select, label, values) {
  const prev = select.value;
  select.replaceChildren(new Option(label,''));
  for (const value of [...new Set(values)].sort()) select.add(new Option(value,value));
  select.value = values.includes(prev) ? prev : '';
}

function renderInventory(entry) {
  if (!isCatalog()) return;
  if (!resourceList) {
    $('#invState').textContent = loadingInventory ? 'Consultando Kubernetes…' : 'Inventario no disponible';
    $('#results').replaceChildren();
    $('#inspector').replaceChildren();
    return;
  }
  const records = resourceList[view];
  populate($('#namespace'),'Todos los namespaces',records.map(r => r.item.namespace));
  const routes = view === 'routes';
  populate($('#filter'),routes ? 'Todos los accesos' : 'Todos los servicios', routes ?
    ['Traefik interno','Traefik externo', ...records.flatMap(r => [r.item.kind, ...r.item.entries])] :
    ['Sin Ingress','Con Ingress','Sin destinos listos', ...records.map(r => r.item.type)]);
  if (entry && [...$('#filter').options].some(opt => opt.value === entry)) $('#filter').value = entry;
  filterInventory();
}

function filterInventory() {
  if (!resourceList || !isCatalog()) return;
  const term = $('#search').value.trim().toLowerCase();
  const ns = $('#namespace').value;
  const filter = $('#filter').value;
  const records = resourceList[view];
  const matches = records.filter(({item,search}) => {
    if ((ns && item.namespace !== ns) || !search.includes(term)) return false;
    if (!filter) return true;
    if (view === 'routes') {
      if (filter === 'Traefik interno') return item.entries.some(e => !entryGroups.external.includes(e));
      if (filter === 'Traefik externo') return item.entries.some(e => entryGroups.external.includes(e));
      return item.kind === filter || item.entries.includes(filter);
    }
    if (filter === 'Sin Ingress') return !item.incoming.length;
    if (filter === 'Con Ingress') return !!item.incoming.length;
    if (filter === 'Sin destinos listos') return item.type !== 'ExternalName' && !item.endpoints.some(e => e.ready !== false);
    return item.type === filter;
  });
  $('#invState').textContent = `${matches.length} de ${records.length} · Kubernetes · ${timeText(inventory.time,true)}`;
  const current = matches.find(row => row.id === chosen[view]) || matches[0];
  chosen[view] = current?.id;
  $('#results').innerHTML = matches.map(row => `<button data-id="${escapeHTML(row.id)}" class="${row === current ? 'active' : ''}">
    <span><strong>${escapeHTML(row.title)}</strong><small>${escapeHTML(row.subtitle)}</small></span>${tag(row.badge)}</button>`).join('')
    || '<p>Sin coincidencias</p>';
  $('#inspector').innerHTML = current ? (view === 'routes' ? showIngress(current.item) : showService(current.item))
    : '<p>Prueba con otro filtro o término de búsqueda.</p>';
}

function heading(item, label) {
  return `<div class="resource"><svg class="art"><use href="/devices.svg#${item.kind ? 'traefik' : 'pods'}"/></svg>
    <div><small>${escapeHTML(label)} · ${escapeHTML(item.namespace)}</small><h2>${escapeHTML(item.name)}</h2></div></div>`;
}
const targetLink = id => `<button class="jump" data-service="${escapeHTML(id)}">${escapeHTML(id)} ↗</button>`;

function destinations(svc, port, visited = []) {
  if (visited.includes(serviceID(svc))) return tag('Alias circular','bad');
  if (svc.type === 'ExternalName') {
    const other = inventory.services[svc.alias];
    return `<div class="alias">DNS → ${escapeHTML(svc.address)} ${other ? targetLink(svc.alias) : ''}</div>`
      + (other ? destinations(other,port,visited.concat(serviceID(svc))) : '');
  }
  const ports = svc.ports.filter(p => !port || p.port === port || p.name === port);
  if (port && !ports.length) return tag('Puerto ausente','bad');
  const endpoints = svc.endpoints.filter(ep => !port || ports.some(p => (p.name || '') in ep.ports));
  if (!endpoints.length) return tag('Sin destinos registrados','bad');
  return `<div class="destinations">${endpoints.map(ep => {
    const actual = ports.map(p => ep.ports[p.name || '']).filter(Boolean);
    return `<div class="destination">${tag(ep.ready === false ? 'No listo' : ep.ready == null ? 'Sin estado' : 'Listo', ep.ready === false ? 'bad' : ep.ready ? 'good' : '')}
      <div><b>${escapeHTML(ep.pod || ep.addresses.join(', '))}</b>
      <small>${escapeHTML([ep.pod && ep.addresses.join(', '), actual.length && 'Puerto ' + actual.join(', '),ep.node].filter(Boolean).join(' · '))}</small></div></div>`;
  }).join('')}</div>`;
}

function traffic(svc) {
  if (!Object.keys(svc.rates).length) return '';
  return `<span class="svcRates" title="Tráfico HTTP medido por Traefik para el servicio, sumando sus rutas">HTTP · 5 min
    ${directions.map(dir=>`<span class="${dir}">${arrow(dir)}${speed(svc.rates[dir])}</span>`).join('')}</span>`;
}

function showIngress(route) {
  const rules = route.rules.map(rule => {
    const key = serviceID(rule);
    const svc = rule.kind === 'Service' && inventory.services[key];
    return `<section class="rule">
      <div class="ruleName">${escapeHTML(rule.match)} ${escapeHTML(rule.path)} ${rule.pathType ? tag(rule.pathType) : ''}</div>
      ${rule.url ? siteLink(rule.url) : ''}
      ${rule.middleware ? `<small>Middleware · ${escapeHTML(rule.middleware)}</small>` : ''}
      <div class="tree">
        <div class="backend">${svc ? targetLink(key) : escapeHTML(rule.kind + ' · ' + rule.name)}
          ${rule.port ? tag('Puerto ' + rule.port) : ''} ${svc ? traffic(svc) : ''}</div>
        ${svc ? destinations(svc,rule.port) : rule.kind === 'Service' ? tag('Service ausente','bad') : ''}
      </div>
    </section>`;
  }).join('');
  return heading(route,route.kind) + `<div class="tags">${tag(route.class)}${route.tls ? tag('TLS','good') : ''}${route.entries.map(e => tag(e)).join('')}</div>
    ${route.entries.includes('websecure-ext') ? '<p class="guard">En Movistar, la regla home-entry-guard solo permite los dos Jellyfin.</p>' : ''}
    <h3>Reglas → Servicios → Destinos</h3>${rules || '<p>Sin reglas</p>'}`;
}

function userActivity(count) {
  if (count == null) return 'Usuarios activos sin medición';
  return (count === 1 ? '1 usuario activo' : count + ' usuarios activos') + ' · últimos 60 s';
}

function showService(svc) {
  const ports = svc.ports.map(p => tag([p.name, p.port + '/' + p.protocol, '→ ' + (p.targetPort ?? p.port),p.nodePort && 'NodePort ' + p.nodePort].filter(Boolean).join(' '))).join('');
  const links = svc.incoming.map(r => {
    const rules = r.rules.filter(rule => rule.kind === 'Service' && serviceID(rule) === serviceID(svc));
    return `<button class="reverse" data-ingress="${escapeHTML(routeID(r))}"><span>${escapeHTML(rules.map(rule => rule.match + ' ' + rule.path).join(' · '))}
       <small>${escapeHTML(routeID(r))}</small></span>↗</button>`;
  }).join('');
  return heading(svc,svc.type) + `<div class="tags">${tag(svc.address === 'None' ? 'Headless' : svc.address)}${svc.external.map(address=>tag(address)).join('')}${traffic(svc)}</div>
    ${'activeUsers' in svc ? tag(userActivity(svc.activeUsers), svc.activeUsers ? 'good' : '') : ''}
    ${svc.urls.length ? `<div class="tags">${svc.urls.map(siteLink).join('')}</div>` : ''}
    <div class="tags">${ports}</div><h3>Destinos</h3>${destinations(svc)}
    <h3>Ingress y rutas de origen · ${svc.incoming.length}</h3>${links || '<p>Sin referencia directa desde un Ingress o IngressRoute.</p>'}`;
}

async function refreshInventory() {
  if (loadingInventory) return;
  loadingInventory = true;
  try {
    const response = await fetch('/api/inventory', {signal: AbortSignal.timeout(20000)});
    if (response.status === 401) return location.reload();
    if (!response.ok) throw new Error();
    inventory = await response.json();
    if (guest) resourceList = {};
    else indexResources();
  } catch {
    resourceList = null;
    $('#nr').textContent = $('#ns').textContent = '';
  } finally {
    loadingInventory = false;
    updateMesh(resourceList && inventory.mesh);
    updateServiceLinks();
    updateSites();
    renderInventory();
  }
}
all('[data-view]').forEach(b => b.onclick = () => setView(b.dataset.view));
$('#fromTraefik').onclick = () => setView('routes', null, entryGroups[selected] ? points[selected][0] : selected);
$('#search').oninput = filterInventory;
$('#namespace').onchange = $('#filter').onchange = filterInventory;
$('#results').onclick = event => {
  const button = event.target.closest('[data-id]');
  if (!button) return;
  chosen[view] = button.dataset.id;
  filterInventory();
  revealSelection();
};
$('#inspector').onclick = event => {
  const link = event.target.closest('button');
  if (!link) return;
  if (link.dataset.service) setView('services',link.dataset.service);
  if (link.dataset.ingress) setView('routes',link.dataset.ingress);
};
function updateMesh(mesh) {
  for (const node of all('.halo')) {
    const unit = node.dataset.unit;
    const reading = mesh?.[unit];
    const count = reading?.clients;
    const label = node.querySelector('small');
    label.textContent = (count ?? '—') + (count === 1 ? ' cliente' : ' clientes');
    label.classList.toggle('online', count > 0);
    const link = node.previousElementSibling;
    // A wired Halo can report its logical mesh parent even on its own router port.
    if (!link?.classList.contains('backhaul')) continue;
    // Keep the configured topology visible when Prometheus is unavailable.
    const kind = reading?.backhaul ?? link.dataset.default;
    const otherParent = reading?.parent && reading.parent !== link.previousElementSibling.dataset.unit;
    link.dataset.kind = kind;
    link.classList.toggle('rerouted', !!otherParent);
    link.querySelector('use').setAttribute('href', '#' + kind);
    link.querySelector('span span').textContent = (otherParent ? reading.parent + ' → ' : '') + (kind === 'wired' ? 'Cable' : 'Wi-Fi');
  }
}

const openIcon = '<svg aria-hidden="true"><use href="#open"/></svg>';
const siteLink = url => `<a class="siteLink" href="${escapeHTML(url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(url)} ${openIcon}</a>`;

// A link cannot go inside a button, so both share a wrapper.
for (const btn of all('#cluster :is([data-service],[data-site])')) {
  const site = document.createElement('span');
  site.className = 'site';
  btn.replaceWith(site);
  site.append(btn);
  site.insertAdjacentHTML('beforeend', `<a class="openSite" target="_blank" rel="noopener noreferrer" hidden>${openIcon}</a>`);
}

function updateSites() {
  const services = resourceList && inventory.services;
  for (const link of all('.openSite')) {
    const {service, site} = link.previousElementSibling.dataset;
    const url = services?.[service ?? site]?.urls[0];
    link.hidden = !url;
    if (!url) continue;
    link.href = url;
    link.title = 'Abrir ' + url;
    link.setAttribute('aria-label', link.title);
  }
  // Narrower buttons can wrap their text and move the cables
  if (view === 'map') drawLinks();
}

function updateServiceLinks() {
  const services = resourceList && inventory.services;
  for (const btn of all('#cluster [data-service]')) {
    const svc = services?.[btn.dataset.service];
    if (svc && 'activeUsers' in svc && !btn.querySelector('.audience')) {
      btn.insertAdjacentHTML('beforeend', `<span class="audience" aria-hidden="true"><svg><use href="#people"/></svg><span></span></span>`);
    }
    btn.disabled = !svc;
    btn.classList.toggle('unready', !!svc && !svc.endpoints.some(e => e.ready !== false));
    btn.title = svc ? btn.dataset.service + (guest ? '' : ' · Ver destinos y rutas') : 'Servicio no disponible en el inventario';
    const badge = btn.querySelector('.audience');
    if (badge) {
      const count = svc?.activeUsers;
      badge.querySelector('span').textContent = count ?? '—';
      badge.classList.toggle('occupied', count > 0);
      btn.title = userActivity(count) + ' · ' + btn.title;
      btn.setAttribute('aria-description', userActivity(count));
    }
  }
}

$('#cluster').addEventListener('click', event => {
  const btn = event.target.closest('[data-service],[data-namespace]');
  if (!btn || guest) return;
  setView('services',btn.dataset.service);
  if (btn.dataset.namespace) {
    $('#namespace').value = btn.dataset.namespace;
    filterInventory();
    window.scrollTo(0,0);
  }
});

if (guest) {
  for (const btn of all('#cluster :is([data-service],[data-namespace])')) {
    btn.setAttribute('aria-disabled', 'true');
    btn.tabIndex = -1;
  }
}

function refreshDashboard() {
  if (document.hidden) return;
  if (!pending) refresh();
  refreshInventory();
}
$('#refreshButton').onclick = refreshDashboard;
setInterval(refreshDashboard, refreshMs);
document.addEventListener('visibilitychange', refreshDashboard);
refreshDashboard();

const initialView = !guest && new URL(location.href).searchParams.get('vista');
if (initialView === 'ingress') setView('routes');
if (initialView === 'servicios') setView('services');
