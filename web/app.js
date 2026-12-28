'use strict';

const $ = selector => document.querySelector(selector);
// Guests only have the topology. The server also withholds the rest.
const guest = 'guest' in document.body.dataset;
const all = selector => [...document.querySelectorAll(selector)];
const directions = ['rx', 'tx'];
const usageFields = ['cpu', 'ram'];
const systemFields = [...directions, ...usageFields];
const systemKeys = new Set(['orangepi5pro-01', 'orangepi5plus-01', 'ultron', 'odroid-hc4-01', 'odroid-hc4-02', 'bridge']);
const arrow = dir => `<svg class="${dir}"><use href="#${dir === 'rx' ? 'down' : 'up'}"/></svg>`;
const points = {
  'pppoe-movistar': ['ONT Movistar', 'MikroTik · pppoe-movistar', 'Fibra principal. Medición PPPoE del MikroTik, incluida toda la casa y los túneles. La entrada HTTPS directa sirve a los dos Jellyfin.'],
  ether4: ['ZTE MU5001 5G', 'MikroTik · ether4', 'Enlace de respaldo. Puede haber tráfico de mantenimiento aunque la fibra esté activa.'],
  ether2: ['Halo 1 · Planta baja', 'MikroTik · ether2', 'Tráfico total del puerto. Entrada hacia el Halo y salida hacia el MikroTik.'],
  ether5: ['switch-1', 'MikroTik · ether5 · Tráfico compartido', 'Tráfico del enlace compartido entre el MikroTik y switch-1, que conecta al Halo de Primera planta y a switch-2. El tráfico local entre switches puede quedar fuera de esta medición.'],
  'orangepi5pro-01': ['Orange Pi 5 Pro', 'Kubernetes · orangepi5pro-01 · 8 GB RAM', 'Tráfico del puerto Ethernet del nodo. CPU y RAM de todo el equipo, incluidos los pods.'],
  'orangepi5plus-01': ['Orange Pi 5 Plus', 'Kubernetes · orangepi5plus-01 · 32 GB RAM', 'Tráfico de los puertos Ethernet del nodo. CPU y RAM de todo el equipo, incluidos los pods.'],
  ultron: ['ODROID H4 Ultra', 'Kubernetes · ultron · 32 GB RAM', 'Suma de los puertos físicos eth0 y enp2s0. Se excluye el puente virtual br1. CPU y RAM de todo el equipo, incluidos los pods.'],
  bridge: ['MikroTik', 'hAP ac³ · Puente LAN', 'Entrada desde la LAN y salida hacia la LAN. La fibra usa el cliente PPPoE del MikroTik.'],
  'vps1-node': ['VPS Amule/Torrents', 'vps1 · eth0', 'Interfaz pública completa del VPS. HAProxy reenvía la web y el correo de respaldo por wg-vps1. Los túneles de los pods son independientes.'],
  'smtp-vps-node': ['VPS SMTP Only', 'vps2 · eth0', 'Interfaz pública del VPS de correo. El SMTP principal entra y sale por wg-smtp.'],
  'wg-vps1': ['wg-vps1', 'MikroTik · WireGuard', 'Web pública hacia Traefik, correo de respaldo hacia Stalwart y gestión. Medido en el extremo del MikroTik.'],
  'wg-smtp': ['wg-smtp', 'MikroTik · WireGuard', 'Túnel entre vps2 y el MikroTik para recepción y envío de correo SMTP. Medido en el router.'],
  'wg-home': ['wg-home', 'MikroTik · WireGuard', 'Acceso del móvil a la red privada por WireGuard. Medido en el MikroTik. Una tasa de cero puede indicar reposo.'],
  internal: ['Traefik interno', 'HTTP · web y websecure', 'Web interna de la LAN y la VPN. Las interfaces de administración de las descargas se miden aquí. El tráfico entre pares se mide en VPN de pods.'],
  external: ['Traefik externo', 'HTTP · VPS y Movistar', 'Los accesos web públicos llegan por vps1 o por la fibra de Movistar. Solo los dos Jellyfin admiten acceso directo por Movistar. Incluye las respuestas de bloqueo.'],
  'odroid-hc4-01': ['NAS 01', 'ODROID HC4 · eth0', 'Interfaz completa de odroid-hc4-01. Sirve por NFS a Jellyfin jopi5, las descargas y Arr stack, entre otros.'],
  'odroid-hc4-02': ['NAS 02', 'ODROID HC4 · eth0', 'Interfaz completa de odroid-hc4-02. Sirve la biblioteca de Jellyfin j64 desde el disco de 8 TB y ejecuta PowerDNS Recursor y Auth.'],
  'nfs-odroid-hc4-01': ['NFS · NAS 01', 'odroid-hc4-01 · nfsd', 'Escrituras (entrada) y lecturas (salida) del servidor NFS para todos sus clientes. Excluye la sobrecarga de red.'],
  'nfs-odroid-hc4-02': ['NFS · NAS 02', 'odroid-hc4-02 · nfsd', 'Escrituras (entrada) y lecturas (salida) del servidor NFS para todos sus clientes. Excluye la sobrecarga de red.'],
  traefik: ['Traefik', 'HTTP · todos los accesos', 'Bytes HTTP de peticiones y respuestas de todos los puntos de entrada, incluida la LAN. Los streams se contabilizan al cerrar la petición.'],
  'web-vps': ['Traefik · web-vps', 'vps1 · HTTP', 'Peticiones y respuestas HTTP desde HAProxy en vps1.'],
  'websecure-vps': ['Traefik · websecure-vps', 'vps1 · HTTPS', 'Tráfico HTTP servido por la entrada HTTPS de vps1.'],
  'websecure-ext': ['Traefik · websecure-ext', 'Movistar · HTTPS', 'Entrada directa de Movistar para Jellyfin j64 y jopi5. Incluye también las respuestas de bloqueo.'],
  'web-ext': ['Traefik · web-ext', 'Movistar · HTTP', 'Entrada HTTP externa de Traefik. La redirección de puerto 80 en el router está desactivada.'],
  websecure: ['Traefik · websecure', 'LAN · HTTPS', 'Entrada HTTPS privada, accesible desde la red local y la VPN.'],
  mail: ['Stalwart', 'stalwart-0 · eth0', 'Todo el tráfico del pod de correo. El SMTP llega directamente desde vps2 o, como respaldo, desde vps1, sin pasar por Traefik.'],
  pods: ['VPN de pods', 'WireGuard · 2 túneles', 'Suma de las interfaces tun0 de los dos pods que conectan directamente con vps1. Se excluye el tráfico de wg-vps1.'],
  amule: ['aMule', 'amule · tun0', 'Túnel propio del pod hacia vps1 para eD2k y Kad.'],
  qbittorrent: ['qBittorrent', 'qbittorrent · tun0', 'Túnel propio del pod hacia vps1 para BitTorrent.'],
};

const dnsPoints = {
  recursor: ['PowerDNS Recursor', 'NAS 02 · Consultas por segundo', 'El Recursor consulta a PowerDNS Auth para las zonas locales. Las salientes incluyen también las consultas a otros servidores DNS.'],
  auth: ['PowerDNS Auth', 'NAS 02 · Consultas por segundo', 'Consultas recibidas por el servidor autoritativo desde todos los clientes, incluido el Recursor.'],
};
const dnsLabels = {questions: 'Recibidas', outgoing: 'Salientes', udp: 'UDP', tcp: 'TCP'};
const meshPoints = {
  halo2: ['Halo 2 · Primera planta', 'Mercusys H3000X · Cable a switch-1', 'El Halo informa de sus clientes y de su conexión a la malla. El tráfico de ether5 incluye también Kubernetes y los NAS.'],
};
const meshState = value => value == null ? 'Sin datos' : value ? 'Conectado' : 'Desconectado';
let selected;
let period = '1h';
let data;
let pending;
let paused = matchMedia('(prefers-reduced-motion: reduce)').matches;
const refreshMs = 30000;
const entryGroups = {
  internal: ['web','websecure'],
  external: ['websecure-ext','websecure-vps','web-vps','web-ext'],
};
const stackedMap = matchMedia('(max-width: 1000px)');
const compact = matchMedia('(max-width: 760px)');

function combine(series, keys) {
  const result = {};
  for (const dir of directions) {
    const arrays = keys.map(key => series[key]?.[dir]);
    if (arrays.some(array => !array)) continue;
    result[dir] = arrays[0].map((_, i) => {
      const samples = arrays.map(array => array[i]);
      return samples.includes(null) ? null : samples.reduce((a, b) => a + b, 0);
    });
  }
  return result;
}

// Traefik has no counter for an entrypoint until it gets its first request, so
// after a restart an unused one has no data. It counts as zero while any other
// entrypoint reports; if none does, Traefik is not being read and stays empty.
function fillIdleEntries(series) {
  const keys = Object.values(entryGroups).flat();
  for (const dir of directions) {
    const known = keys.map(key => series[key]?.[dir]).filter(Boolean);
    if (!known.length) continue;
    for (const key of keys) {
      const own = series[key]?.[dir];
      series[key] = {...series[key], [dir]: known[0].map((_, i) =>
        own?.[i] ?? (known.some(array => array[i] != null) ? 0 : null))};
    }
  }
}

const units = ['b/s', 'kb/s', 'Mb/s', 'Gb/s', 'Tb/s'];
const number = new Intl.NumberFormat('es-ES', { maximumSignificantDigits: 3 });
function format(value) {
  if (value == null) return ['—', ''];
  let i = 0;
  while (value >= 1000 && i < units.length - 1) { value /= 1000; i++; }
  return [number.format(value), units[i]];
}
const speed = value => format(value).join(' ').trim();
const current = (key, dir) => data?.series[key]?.[dir]?.at(-1);
const timeText = (t, seconds = false) => new Date(t * 1000).toLocaleTimeString('es-ES', {
  hour: '2-digit', minute: '2-digit', ...(seconds ? {second: '2-digit'} : {})
});

const devices = [
  // id, metric, icon, name, class, desktop x/y, mobile x/y
  ['vps1', 'vps1-node', 'server', points['vps1-node'][0], 'remote', 12, 14, 17, 7],
  ['smtp', 'smtp-vps-node', 'server', points['smtp-vps-node'][0], 'remote', 29, 14, 50, 7],
  ['mobile', 'wg-home', 'phone', 'Móvil', 'remote', 39, 14, 83, 7],
  ['peer', 'pods', 'shield', 'VPN de pods', 'wire', 6.25, 29, 18, 38],
  ['vps1VPN', 'wg-vps1', 'shield', 'wg-vps1', 'wire', 17.75, 29, 17, 25],
  ['smtpVPN', 'wg-smtp', 'shield', 'wg-smtp', 'wire', 29, 29, 50, 25],
  ['homeVPN', 'wg-home', 'shield', 'wg-home', 'wire', 39, 29, 83, 25],
  ['fiber', 'pppoe-movistar', 'ont', 'ONT Movistar', 'wan', 17, 53, 23, 50],
  ['backup', 'ether4', 'backup', 'ZTE MU5001 5G', 'wan', 17, 82, 77, 50],
  ['router', 'bridge', 'router', 'MikroTik', 'hub', 27.05, 63, 50, 70.5],
  ['switch-1', 'ether5', 'switch', 'switch-1', 'switch', 36.55, 54, 50, 87],
  ['switch-2', null, 'switch', 'switch-2', 'switch', 45.5, 40, 31, 124],
  ['switch-3', null, 'switch', 'switch-3', 'switch', 51.6, 40, 73, 124],
  ['nas1', 'odroid-hc4-01', 'nas', 'NAS 01', 'nas', 0, 0, 25, 0],
  ['nas2', 'odroid-hc4-02', 'nas', 'NAS 02', 'nas', 0, 0, 75, 0],
];
const branches = [
  ['pods','pods','VPN de pods','WireGuard'],
  ['external','traefik','Traefik externo'],
  ['internal','traefik','Traefik interno'],
  ['mail','mail','Mail stack'],
];
// RX follows the path into the home. Tunnel counters label the remote legs.
// The only physical paths from the Internet to the LAN are the two WANs.
const edges = [
  ['vps1', 'internet', 'pods', 'peer'],
  ['vps1', 'internet', 'wg-vps1', 'vps1VPN'],
  ['smtp', 'internet', 'wg-smtp', 'smtpVPN'],
  ['mobile', 'internet', 'wg-home', 'homeVPN'],
  ['internet', 'fiber', 'pppoe-movistar'], ['fiber', 'router', 'pppoe-movistar'],
  ['internet', 'backup', 'ether4'], ['backup', 'router', 'ether4'],
  ['router', 'halo1', 'ether2'], ['router', 'switch-1', 'ether5'],
  ['switch-1', 'halo2'], ['switch-1', 'switch-2'], ['switch-2', 'switch-3'],
  ['switch-3', 'nas1', 'odroid-hc4-01'], ['switch-3', 'nas2', 'odroid-hc4-02'],
  ...branches.map(([key]) => ['switch-2',key,key]),
  ['nas1', 'share1', 'nfs-odroid-hc4-01'], ['nas2', 'share2', 'nfs-odroid-hc4-02'],
  ['share1', 'disk1'], ['share1', 'disk2'], ['share2', 'disk3'],
  ['disk1', 'nasJopi'], ['disk2', 'nasArr'], ['disk3', 'nasJ64'],
  ['nas2', 'recursor'],
];

function build() {
  $('#nodes').innerHTML = devices.map(([id, key, icon, name, type, x, y, mx, my]) => {
    const art = `<svg class="art" aria-hidden="true"><use href="/devices.svg#${icon}"/></svg>`;
    const tag = key ? 'button' : 'div';
    const metric = key ? `data-key="${key}"` : '';
    return `<${tag} id="${id}" ${metric} class="node ${type}" style="--x:${x}%;--y:${y}%;--mx:${mx}%;--my:${my}%">
      ${type === 'wire' ? '' : art}
      <span class="caption"><strong>${type === 'wire' ? art : ''}${name}</strong>${type === 'hub' ? '<small>hAP ac³</small><span class="pppoe">PPPoE Client</span>' :
        type === 'nas' ? '<small>ODROID HC4 · 4 GB</small>' : key === 'ether5' ? '<small>ether5 · Compartido</small>' : ''}
        ${systemKeys.has(key) ? '<span class="usage"></span>' : ''}
        ${key && type !== 'hub' && id !== 'mobile' ? '<span class="rates"></span>' : ''}
        ${type === 'wan' ? '<small>' + (id === 'fiber' ? 'Principal' : 'Respaldo') + '</small>' : '' }</span>
    </${tag}>`;
  }).join('');
  $('#nodes').insertAdjacentHTML('beforeend', `<button id="internet" class="node remote" style="--x:5.75%;--y:65%;--mx:50%;--my:38%" title="Cómo leer las conexiones de Internet">
    <svg class="art"><use href="/devices.svg#earth"/></svg><span class="caption"><strong>Internet</strong></span></button>`);
  for (const [key,icon,name,subtitle] of branches) {
    const branch = $('#' + key + 'Branch');
    branch.insertAdjacentHTML('afterbegin', `<button id="${key}" class="node gateway" data-key="${key}">
      <svg class="art"><use href="/devices.svg#${icon}"/></svg>
      <span class="caption"><strong>${name}</strong>
        ${subtitle ? '<small>' + subtitle + '</small>' : ''}
        <span class="rates"></span></span></button>`);
  }
  $('#internet').onclick = () => $('#help').showModal();
  for (const [key, [name, source]] of Object.entries(points)) {
    $('tbody').insertAdjacentHTML('beforeend', `<tr data-key="${key}"><td><button>${name}</button></td><td>${source}</td><td class="rx"></td><td class="tx"></td></tr>`);
  }
  for (const dir of systemFields) {
    $('.plots').insertAdjacentHTML('beforeend', `<article class="panel ${dir}">
      <div class="summary"><span></span><small></small><div class="reading"></div></div>
      <div class="graph"><svg preserveAspectRatio="none" aria-hidden="true"></svg><div class="tip" hidden></div></div>
      <div class="axis"></div></article>`);
  }
  bindCharts();
  for (const btn of all('[data-range]')) btn.onclick = () => {
    if (period === btn.dataset.range) return;
    period = btn.dataset.range;
    all('[data-range]').forEach(b => b.setAttribute('aria-pressed', b === btn));
    if (data) data = {...data, series: {}};
    update();
    refresh();
  };
  $('#motion').onclick = () => { paused = !paused; motion(); };
  motion();
  $('#expandButton').onclick = () => expand(!document.body.classList.contains('expanded'));

  all('.graph').forEach(graph => {
    graph.onpointermove = event => {
      const box = graph.getBoundingClientRect();
      tooltip(Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)));
    };
    graph.onpointerleave = () => tooltip(null);
  });
  new ResizeObserver(() => { drawLinks(); positionChart(); }).observe($('#map'));
  document.fonts.ready.then(drawLinks);
}

function buttonState(node, icon, name) {
  node.title = name;
  node.setAttribute('aria-label', name);
  node.querySelector('use').setAttribute('href', '#' + icon);
}
function applyTheme(light) {
  document.documentElement.dataset.theme = light ? 'light' : 'dark';
  $('meta[name="theme-color"]').content = light ? '#f0f5fb' : '#080e19';
  buttonState($('#theme'), light ? 'moon' : 'sun', light ? 'Activar modo oscuro' : 'Activar modo claro');
}

function setupTheme() {
  let saved;
  try { saved = localStorage.getItem('nexo.theme'); } catch { /* Storage is optional. */ }
  applyTheme(saved === 'light');
  $('#theme').onclick = () => {
    applyTheme(document.documentElement.dataset.theme !== 'light');
    try { localStorage.setItem('nexo.theme', document.documentElement.dataset.theme); } catch { /* Keep it for this tab. */ }
  };
}

function motion() {
  $('#map').classList.toggle('paused', paused);
  buttonState($('#motion'), paused ? 'play' : 'pause', paused ? 'Reanudar animación' : 'Pausar animación');
}
function expand(value) {
  document.body.classList.toggle('expanded', value);
  buttonState($('#expandButton'), value ? 'shrink' : 'expand', value ? 'Reducir mapa' : 'Ampliar mapa');
}

function pulseDuration(bps, length) {
  // 9 px/s for background traffic, rising gradually to 56 px/s at 1 Mb/s.
  const activity = Math.max(0, Math.min(1, Math.log10(bps / 10000) / 2));
  // One animation cycle travels 104 units on a normalized 100-unit path.
  return Math.max(3, length * 1.04 / (9 + 47 * activity));
}

// Follow the cable's straight runs with a small radius at each turn.
function cablePath(...points) {
  function towards([x,y], [u,v]) {
    const fraction = Math.min(.5, 12 / (Math.hypot(u-x,v-y) || 1));
    return [x + (u-x)*fraction, y + (v-y)*fraction];
  }
  let path = `M${points[0]}`;
  for (let i=1; i<points.length-1; i++) {
    const bend = points[i];
    path += ` L${towards(bend, points[i-1])} Q${bend} ${towards(bend, points[i+1])}`;
  }
  return path + ` L${points.at(-1)}`;
}

function drawLinks() {
  const box = $('#map').getBoundingClientRect();
  if (!box.width) return;
  const vertical = stackedMap.matches;
  function anchor(id) {
    const node = $('#' + id);
    const rect = (node.querySelector('.art') || node).getBoundingClientRect();
    return [rect.left - box.left + rect.width / 2 - 1, rect.top - box.top + rect.height / 2 - 1];
  }
  function bottom(selector) {
    return $(selector).getBoundingClientRect().bottom - box.top;
  }
  const rail = $('#cluster').getBoundingClientRect().left - box.left - 10;
  const previous = all('#cables .link');
  const measure = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  $('#cables').innerHTML = edges.map(([from, to, key, tunnel], index) => {
    const [x,y] = anchor(from), [u,v] = anchor(to);
    const branch = branches.some(([id]) => id === to);
    let clip = '';
    let path = cablePath([x,y], [u,v]);
    if (tunnel && !vertical) {
      // Clip the label out of a continuous path to keep one pulse per lane.
      const [a,b] = anchor(tunnel);
      const end = bottom('#' + tunnel) + 5;
      clip = `<clipPath id="gap-${tunnel}">
        <rect width="${box.width}" height="${b}"/>
        <rect y="${end}" width="${box.width}" height="${box.height-end}"/>
      </clipPath>`;
      const bend = Math.max(end+15, box.height * .37) + index * 21;
      const landing = u + (index - 1.5) * 12;
      path = cablePath([x,y], [a,y], [a,bend], [landing,bend], [landing,v]);
    } else if (tunnel === 'peer') {
      const rail = box.width * .021;
      path = cablePath([x,y], [rail,y], [rail,v], [u,v]);
    } else if (tunnel) {
      const bend = (bottom('#' + tunnel) + v) / 2;
      path = cablePath([x,y], [x,bend], [u,bend], [u,v]);
    } else if (to.startsWith('halo') || (vertical && to === 'switch-1')) {
      const start = bottom('#' + from + ' .caption');
      path = vertical && to === 'halo1'
        ? cablePath([x-16,start], [x-16,start+19], [u,start+19], [u,v])
        : cablePath([x,start], [u,v]);
    } else if (branch) {
      // Each service has its own meter, separate from the physical uplink.
      path = cablePath([rail,v], [u,v]);
    } else if (to === 'nas1' || to === 'nas2') {
      if (vertical) {
        const side = to === 'nas1' ? 17 : 6;
        const port = x + (to === 'nas1' ? -7 : 7);
        const turn = y - (to === 'nas1' ? 38 : 50);
        path = cablePath([port,y], [port,turn], [side,turn], [side,v], [u,v]);
      } else {
        const lane = x + (to === 'nas1' ? 6 : -6);
        path = cablePath([lane,y], [lane,v], [u,v]);
      }
    } else if (vertical && to === 'switch-2') {
      path = cablePath([x,y], [27,y], [27,v], [u,v]);
    } else if (!vertical && to === 'switch-2') {
      path = cablePath([x,y], [u - (u-x)*.35,v], [u,v]);
    } else if (from.startsWith('nas') || from.startsWith('share') || from.startsWith('disk')) {
      // Only the NAS-wide NFS segment has its own byte counters.
      const source = $('#' + from);
      const nas = source.classList.contains('nas');
      const origin = nas ? source.querySelector(vertical ? '.art' : '.caption') : source;
      const start = origin.getBoundingClientRect().right - box.left + (nas || from.startsWith('disk') ? 3 : 0);
      const end = $('#' + to).getBoundingClientRect().left - box.left - 1;
      // On phones, run the vertical segment outside the NAS caption.
      const bend = (nas && vertical) ? end - 7 : (start + end) / 2;
      path = Math.abs(y-v) < 1 ? cablePath([start,y], [end,v])
        : cablePath([start,y], [bend,y], [bend,v], [end,v]);
    } else if (!vertical && to === 'fiber') {
      const turn = x + (u-x)*.34;
      path = cablePath([x,y], [turn,y], [turn,v], [u,v]);
    } else if (!vertical && from === 'fiber') {
      const turn = x + (u-x)*.66;
      path = cablePath([x,y], [turn,y], [turn,v], [u,v]);
    } else if (!vertical && to === 'backup') {
      path = cablePath([x,y], [x,v], [u,v]);
    } else if (!vertical && from === 'backup') {
      const turn = x + (u-x)*.36;
      path = cablePath([x,y], [turn,y], [turn,v+25], [u,v]);
    } else if (vertical && from === 'internet') {
      const turn = y + 34;
      path = cablePath([x,y], [x+(u-x)*.48,y], [x+(u-x)*.48,turn], [u,turn], [u,v]);
    } else if (vertical && to === 'router') {
      const turn = bottom('#' + from + ' .caption') + 10;
      path = cablePath([x,bottom('#' + from + ' .caption')], [x,turn], [u,v]);
    }
    if (!key) return `<g class="link physical" data-from="${from}" data-to="${to}"><path class="track" d="${path}"/></g>`;
    measure.setAttribute('d', path);
    const length = measure.getTotalLength();
    // The animation points towards the cluster. NFS reads leave the NAS.
    const lanes = directions.map((dir,i) => {
      const offset = (i ? 1 : -1) * 3;
      const shift = [branch ? 0 : offset, vertical && to === 'router' && x < u ? -offset : offset];
      const reverse = from.startsWith('nas') ? dir === 'rx' : dir === 'tx';
      const bps = current(key, dir);
      const track = `<path d="${path}" class="track"/>`;
      let pulse = '';
      if (bps > 0) {
        const duration = pulseDuration(bps, length);
        // Slow pulses can outlast the 30 s refresh. Resume at the same position.
        const old = previous[index]?.querySelector('.' + dir + ' .packet');
        const position = old?.getAnimations()[0]?.effect.getComputedTiming().progress;
        const phase = position == null ? .2 + (index % 4) * .1 : reverse ? 1 - position : position;
        pulse = `<path pathLength="100" class="packet${reverse ? ' reverseFlow' : ''}"
          style="animation-duration:${duration}s;animation-delay:${-phase * duration}s" d="${path}"/>`;
      }
      return `<g transform="translate(${shift})" class="${dir}">${track}${pulse}</g>`;
    }).join('');
    return `${clip}<g ${clip ? `clip-path="url(#gap-${tunnel})"` : ''} data-from="${from}" data-to="${to}" class="link${current(key,'rx') || current(key,'tx') ? ' active' : ''}">${lanes}</g>`;
  }).join('');

  // The shared rail ties the service paths to the three Kubernetes boards.
  const [x,y] = anchor('switch-2');
  const boards = all('.machines li').map(el => {
    const rect = el.getBoundingClientRect();
    return rect.left + rect.width / 2 - box.left;
  });
  const row = bottom('.machines') - 7;
  const cable = vertical
    ? cablePath([x,bottom('#switch-2 .caption')], [x,y+48], [rail,y+48], [rail,row], [boards.at(-1),row])
    : cablePath([x,y], [x,row], [boards.at(-1),row]);
  const end = anchor('mail')[1] + 3;
  $('#cables').insertAdjacentHTML('beforeend', `<g data-from="switch-2" data-to="cluster">
    <path class="track ports" d="${cable} M${rail} ${row} V${end}
      ${boards.map(cx => `M${cx} ${row} v-6`).join(' ')}"/>
    <circle class="junction" cx="${rail}" cy="${row}" r="5"/>
  </g>`);
}

const card = $('#detail');
let chartAnchor;

function closeChart() {
  if (!chartAnchor) return;
  chartAnchor.classList.remove('selected');
  chartButton(chartAnchor).setAttribute('aria-expanded', 'false');
  chartAnchor = null;
  card.hidden = true;
}

function chartButton(node) {
  return node.querySelector('button') || node;
}

function showChart(node) {
  closeChart();
  chartAnchor = node;
  selected = node.dataset.key ?? node.dataset.mesh;
  renderWan();
  node.classList.add('selected');
  chartButton(node).setAttribute('aria-expanded', 'true');
  card.scrollTop = 0;
  const [name, source, description] = points[selected] ?? meshPoints[selected] ?? dnsPoints[selected];
  card.classList.toggle('routerChart', selected === 'bridge');
  $('#pppoeTraffic').hidden = selected !== 'bridge';
  $('#sharedTraffic').hidden = !meshPoints[selected];
  $('#target').textContent = name;
  $('#source').textContent = source;
  $('#description').textContent = description;
  $('#fromTraefik').hidden = guest || !['traefik', ...Object.keys(entryGroups), ...Object.values(entryGroups).flat()].includes(selected);
  card.hidden = false;
  plots();
  positionChart();
}

function positionChart() {
  if (!chartAnchor) return;
  // Several labels extend beyond their device's button.
  const box = chartAnchor.getBoundingClientRect();
  const caption = chartAnchor.querySelector('.caption')?.getBoundingClientRect() || box;
  const left = Math.min(box.left, caption.left);
  const right = Math.max(box.right, caption.right);
  const top = Math.min(box.top, caption.top);
  const bottom = Math.max(box.bottom, caption.bottom);
  const gap = chartAnchor.classList.contains('wan') ? 26 : 14, margin = 10;
  const width = document.documentElement.clientWidth, height = window.innerHeight;
  const w = card.offsetWidth;
  const side = Math.max(left, width - right) >= w + gap + margin;
  const below = height - bottom >= top;
  const available = Math.max(top, height - bottom) - gap - margin;
  const maxHeight = side ? height - 2*margin : Math.min(height - 2*margin, available);
  card.classList.toggle('short', maxHeight < 390);
  card.style.maxHeight = maxHeight + 'px';
  const h = card.offsetHeight;
  const x = side ? (width - right >= left ? right + gap : left - w - gap) : (left + right - w) / 2;
  const y = side ? (top + bottom - h) / 2 : (below ? bottom + gap : top - h - gap);
  card.style.left = Math.max(margin, Math.min(x, width - w - margin)) + 'px';
  card.style.top = Math.max(margin, Math.min(y, height - h - margin)) + 'px';
}

function bindCharts() {
  $('#pppoeTraffic').onclick = () => showChart($('#fiber'));
  $('#sharedTraffic').onclick = () => showChart($('#switch-1'));
  for (const node of all('[data-key],[data-mesh]')) {
    const button = chartButton(node);
    button.setAttribute('aria-controls', 'detail');
    button.setAttribute('aria-expanded', 'false');
    node.onclick = () => {
      if (chartAnchor === node) closeChart();
      else showChart(node);
    };
  }
  $('#closeChart').onclick = closeChart;
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || $('dialog[open]')) return;
    if (chartAnchor) closeChart();
    else expand(false);
  });
  window.addEventListener('resize', positionChart);
  window.addEventListener('scroll', positionChart);
  $('#overview').addEventListener('scroll', positionChart);
  new ResizeObserver(positionChart).observe(card);
}

function showCheck() {
  const checks = data?.checks || {};
  const info = $('#check');
  info.textContent = '';
  info.className = '';
  if (selected === 'pppoe-movistar' && checks['1.1.1.1'] != null) {
    info.textContent = checks['1.1.1.1'] ? 'Fibra disponible' : 'Fibra sin respuesta';
    info.className = checks['1.1.1.1'] ? 'ok' : 'warning';
  } else if (selected === 'ether4' && checks.ether4 != null) {
    info.textContent = checks.ether4 ? 'Respaldo con enlace' : 'Respaldo sin enlace';
    info.className = checks.ether4 ? 'ok' : 'warning';
  } else {
    const source = {'wg-vps1':'vps1-node', 'wg-smtp':'smtp-vps-node'}[selected];
    if (checks[source] != null) {
      const age = Math.max(0, data.end - checks[source]);
      info.textContent = 'WireGuard · Último handshake hace ' + (age < 180 ? age + ' s' : Math.floor(age/60) + ' min');
      if (age >= 300) info.className = 'warning';
    }
  }
}

function chartFields(key) {
  if (key === 'recursor') return ['questions', 'outgoing'];
  if (key === 'auth') return ['udp', 'tcp'];
  if (meshPoints[key]) return ['clients', 'connected'];
  return systemKeys.has(key) ? systemFields : directions;
}

function chartValue(field, value) {
  if (value == null) return '—';
  if (dnsLabels[field]) return number.format(value) + ' q/s';
  if (field === 'clients') return value + (value === 1 ? ' cliente' : ' clientes');
  if (field === 'connected') return meshState(value);
  if (usageFields.includes(field)) return number.format(value) + '%';
  return speed(value);
}

function tooltip(fraction) {
  all('.graph .tip').forEach((el, i) => {
    el.hidden = true;
    if (fraction == null || !data) return;
    const field = chartFields(selected)[i];
    if (!field) return;
    const values = data.series[selected]?.[field];
    if (!values) return;
    const index = Math.round(fraction * (values.length-1));
    el.hidden = false;
    el.style.left = (100 * index / (values.length-1)) + '%';
    el.style.setProperty('--shift', fraction < .22 ? '0%' : fraction > .78 ? '-100%' : '-50%');
    el.dataset.label = timeText(data.start + index * data.step, true) + ' · ' + chartValue(field, values[index]);
  });
}

function plots() {
  showCheck();
  tooltip(null);
  const fields = chartFields(selected);
  for (const [i,dir] of systemFields.entries()) {
    const root = $('.plots .' + dir);
    const field = fields[i];
    root.hidden = !field;
    if (!field) continue;
    const percent = usageFields.includes(field);
    const values = data?.series[selected]?.[field] || [];
    const peak = Math.max(0, ...values);
    const latest = values.at(-1);
    const title = root.querySelector('.summary span');
    const reading = root.querySelector('.reading');
    if (percent) {
      title.textContent = field.toUpperCase();
      reading.textContent = chartValue(field, latest);
    } else if (dnsPoints[selected]) {
      title.textContent = dnsLabels[field];
      reading.textContent = chartValue(field, latest);
    } else if (meshPoints[selected]) {
      title.textContent = field === 'clients' ? 'Clientes' : 'Red mesh';
      reading.textContent = field === 'clients' ? (latest ?? '—') : meshState(latest);
    } else {
      title.innerHTML = arrow(dir) + (dir === 'rx' ? 'Entrada' : 'Salida');
      const [val, unit] = format(latest);
      reading.innerHTML = `<b>${val}</b> ${unit}`;
    }
    const graph = root.querySelector('.graph');
    graph.dataset.message = values.some(v => v != null) ? '' : (pending && !data ? 'Consultando…' : 'Sin datos');
    // Keep missing samples as gaps, including the area under each segment.
    let line = '', area = '', start = null;
    values.forEach((value,i) => {
      if (value == null) return;
      const x = (1000*i/(values.length-1)).toFixed(2);
      const y = (96 - value / (percent ? 100 : peak || 1) * 90).toFixed(2);
      const point = start != null && meshPoints[selected] ? `H${x}V${y}` : `${start == null ? 'M' : 'L'}${x} ${y}`;
      line += point;
      area += point;
      start ??= x;
      if (values[i+1] == null) { area += `V100H${start}Z`; start = null; }
    });
    const svg = graph.querySelector('svg');
    svg.setAttribute('viewBox','0 0 1000 100');
    svg.innerHTML = `<defs><linearGradient id="fill-${dir}" x2="0" y2="1">
        <stop stop-color="currentColor" stop-opacity=".32"/><stop offset="1" stop-color="currentColor" stop-opacity=".015"/>
      </linearGradient></defs>
      <path d="${area}" fill="url(#fill-${dir})"/><path d="${line}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>`;
    root.querySelector('.axis').innerHTML = data ? [0,1,2,3,4].map(i =>
      `<span>${timeText(data.start+i*(data.end-data.start)/4)}</span>`).join('') : '';
    root.querySelector('.summary small').textContent = !percent && field !== 'connected' && values.some(v => v != null)
      ? 'Máx. ' + (field === 'clients' ? peak : chartValue(field, peak)) : '';
  }
}

// RouterOS still identifies the Movistar fiber route as "mikrotik".
const wanNames = {zte: 'ZTE 5G', mikrotik: 'ONT Movistar'};
const wanActions = {zte: 'Conmutar a ZTE 5G', mikrotik: 'Conmutar a la ONT'};
const wanTargets = {'pppoe-movistar': 'zte', ether4: 'mikrotik'};
const wanLines = {'pppoe-movistar': 'mikrotik', ether4: 'zte'};
const wanDialog = $('#wanDialog');
let verifiedWan;
let wanTarget;
let testingWan;
let wanPending;

function renderWan() {
  const target = !guest && 'wan' in document.body.dataset && wanTargets[selected];
  $('#wanControl').hidden = !target;
  if (!target) return;
  const fiber = $('#fiber').classList.contains('inUse');
  const backup = $('#backup').classList.contains('inUse');
  const name = fiber === backup ? 'sin confirmar' : fiber ? wanNames.mikrotik : wanNames.zte;
  $('#wanState').textContent = 'Salida · ' + name;
  $('#switchWan').textContent = wanActions[target];
}

async function wanRequest(target, change, test = false) {
  const message = $('#wanMessage');
  const cancel = $('#cancelWan');
  const confirm = $('#confirmWan');
  const action = test ? 'speed/' + target : target;
  const path = '/wan/' + action;
  const controller = new AbortController();
  wanPending = controller;
  const timeout = setTimeout(() => controller.abort(), test ? 42000 : change ? 22000 : 15000);
  cancel.disabled = change;
  cancel.textContent = 'Cancelar';
  confirm.hidden = true;
  message.textContent = test ? 'Midiendo la descarga y la latencia desde el MikroTik…'
    : change ? 'Cambiando la salida…' : 'Comprobando las dos rutas…';
  try {
    const response = await fetch(change ? path : '/wan/status', {
      method: change ? 'POST' : 'GET', redirect: 'manual', signal: controller.signal,
      headers: change ? {'X-Nexo-Confirm': action} : {},
    });
    if (wanPending !== controller) return;
    if (response.type === 'opaqueredirect') {
      // Login resumes at a GET, so confirmation is always explicit.
      location.assign(path);
      return;
    }
    if (response.status === 403) {
      message.textContent = 'Se requiere una cuenta de administrador de Authentik.';
      return;
    }
    const result = await response.json();
    if (wanPending !== controller) return;
    if (test) {
      if (!response.ok || result.target !== target || !Number.isFinite(result.down_mbps)) {
        message.textContent = result.error || 'No se pudo medir esta línea.';
        return;
      }
      const format = (value, digits = 2) => value.toLocaleString('es-ES', {maximumFractionDigits: digits});
      const mbps = result.down_mbps;
      const mibPerSecond = mbps * 1e6 / (8 * 1024 ** 2);
      message.textContent = 'Desde el MikroTik hasta Cloudflare por ' + wanNames[target] + '.';
      $('#speedBytes').textContent = format(mibPerSecond, mibPerSecond < 0.01 ? 4 : 2) + ' MiB/s';
      $('#speedBits').textContent = mbps >= 1000 ? format(mbps / 1000, 3) + ' Gbps' : format(mbps) + ' Mbps';
      $('#speedLatency').textContent = Number.isFinite(result.latency_ms)
        ? format(result.latency_ms) + ' ms' : 'Sin respuesta';
      $('#speedResult').hidden = false;
      return;
    }
    if (change && !result.active) verifiedWan = null;
    if (result.active) {
      // Keep the new reading while the exporter and the traffic cache catch up.
      verifiedWan = {active: result.active, expires: Date.now() + 75000};
      updateExit();
    }
    if (!response.ok) {
      message.textContent = result.error + (result.active ? ' Salida actual · ' + wanNames[result.active] : '');
    } else if (result.active === target && result.preferred === target) {
      message.textContent = wanNames[target] + (change ? ' es ahora la salida de casa.' : ' ya es la salida de casa.');
    } else if (!result.available.includes(target) || result.preferred === target) {
      message.textContent = wanNames[target] + ' no está disponible. La salida sigue por ' + wanNames[result.active] + '.';
    } else {
      message.textContent = 'Salida actual · ' + wanNames[result.active] + '. El cambio afecta a toda la casa y puede interrumpir conexiones abiertas. ' +
        (target === 'zte' ? 'El ZTE consumirá datos móviles.' : 'El ZTE quedará como respaldo.');
      confirm.hidden = false;
    }
  } catch {
    if (wanPending === controller) message.textContent = test ? 'No se pudo obtener el resultado de la prueba.'
      : 'No se pudo verificar la salida. Comprueba el mapa antes de volver a intentarlo.';
  } finally {
    clearTimeout(timeout);
    if (wanPending === controller) {
      wanPending = null;
      cancel.disabled = false;
      if (confirm.hidden) cancel.textContent = 'Cerrar';
    }
  }
}

function openWan(target, test = false) {
  wanTarget = target;
  testingWan = test;
  $('#speedResult').hidden = true;
  $('#wanTitle').textContent = test ? 'Prueba de velocidad · ' + wanNames[target] : wanActions[target];
  $('#confirmWan').textContent = test ? 'Iniciar prueba' : 'Confirmar cambio';
  wanDialog.showModal();
  if (!test) return wanRequest(target, false);
  $('#cancelWan').textContent = 'Cancelar';
  $('#confirmWan').hidden = false;
  $('#wanMessage').textContent = 'El MikroTik medirá la descarga y la latencia con Cloudflare sin cambiar la salida de casa. ' +
    'Descarga hasta 120 MB.';
}

$('#switchWan').onclick = () => openWan(wanTargets[selected]);
$('#testWan').onclick = () => openWan(wanLines[selected], true);
$('#confirmWan').onclick = () => wanRequest(wanTarget, true, testingWan);
$('#cancelWan').onclick = () => wanDialog.close();
wanDialog.oncancel = event => { if ($('#cancelWan').disabled) event.preventDefault(); };
wanDialog.onclose = () => {
  wanPending?.abort();
  wanPending = null;
  wanTarget = null;
};

function updateExit() {
  const checks = verifiedWan?.expires > Date.now() ? {
    'route-pppoe-movistar': Number(verifiedWan.active === 'mikrotik'),
    'route-ether4': Number(verifiedWan.active === 'zte'),
    'route-other': 0,
  } : data?.checks || {};
  const fiber = checks['route-pppoe-movistar'];
  const backup = checks['route-ether4'];
  const other = checks['route-other'];
  const known = [fiber,backup,other].every(value => value === 0 || value === 1);
  const status = !known ? 'Sin datos' : other ? 'Otra ruta' : !fiber && !backup ? 'Sin ruta' : '';
  for (const [id,active,role] of [['fiber',fiber,'Principal'],['backup',backup,'Respaldo']]) {
    const node = $('#' + id);
    node.classList.toggle('inUse', !status && !!active);
    node.querySelector('small').textContent = status || (active ? role + ' · Activa' : role);
  }
  renderWan();
}

const meterMonth = new Intl.DateTimeFormat('es-ES', {timeZone:'Europe/Madrid', month:'numeric', year:'numeric'});
const meterDate = new Intl.DateTimeFormat('es-ES', {timeZone:'Europe/Madrid', day:'numeric', month:'short'});
const kWh = new Intl.NumberFormat('es-ES', {minimumFractionDigits:1, maximumFractionDigits:1});
const cost = new Intl.NumberFormat('es-ES', {style:'currency', currency:'EUR'});
const madridHour = new Intl.DateTimeFormat('es-ES', {timeZone:'Europe/Madrid', hour:'numeric', hourCycle:'h23'});

function forecastCost(euros, start, end) {
  if (end - start < 3600) return null;
  // Midnight in Madrid can have a different UTC offset after a DST change.
  const parts = meterMonth.formatToParts(end * 1000);
  const part = key => Number(parts.find(p => p.type === key).value);
  const nextUTC = Date.UTC(part('year'), part('month'), 1);
  const nextMonth = nextUTC / 1000 - Number(madridHour.format(nextUTC)) * 3600;
  return euros * (nextMonth - start) / (end - start);
}

function updateEnergy() {
  const {watts, watt_hours, euros, start_seconds} = data?.energy || {};
  $('#inputWatts').textContent = (Number.isFinite(watts) ? watts.toLocaleString('es-ES', {maximumFractionDigits:1}) : '—') + ' W';
  const start = new Date(start_seconds * 1000);
  const known = Number.isFinite(start_seconds) && meterMonth.format(start) === meterMonth.format(data.end * 1000)
    && Number.isFinite(watt_hours) && Number.isFinite(euros);
  const date = known ? meterDate.format(start) : '';
  $('#meterPeriod').textContent = known ? 'Desde ' + date : 'Este mes';
  $('#wattHours').textContent = (known ? kWh.format(watt_hours / 1000) : '—') + ' kWh';
  $('#euros').textContent = known ? cost.format(euros) : '— €';
  const estimate = known ? forecastCost(euros, start_seconds, data.end) : null;
  $('#forecastEuros').textContent = estimate == null ? '— €' : cost.format(estimate);
}

function update() {
  updateExit();
  updateEnergy();
  for (const node of all('[data-mesh]')) {
    const state = current(node.dataset.mesh, 'connected');
    const label = node.querySelector('.meshState');
    label.textContent = meshState(state);
    label.classList.toggle('online', state === 1);
    label.classList.toggle('offline', state === 0);
  }
  for (const node of all('#map [data-key]')) {
    const key = node.dataset.key;
    const rates = node.querySelector('.rates');
    if (rates) rates.innerHTML = directions.map(dir =>
      `<span class="${dir}">${arrow(dir)}${speed(current(key,dir))}</span>`).join('');
    const usage = node.querySelector('.usage');
    if (usage) usage.innerHTML = usageFields.map(field => {
      const value = current(key, field);
      return `<span>${field.toUpperCase()} <strong class="${field}">${value == null ? '—' : Math.round(value) + '%'}</strong></span>`;
    }).join('');
    node.classList.toggle('missing', chartFields(key).every(d => current(key,d) == null));
  }
  for (const row of all('tbody tr')) {
    for (const dir of directions) row.querySelector('.' + dir).textContent = speed(current(row.dataset.key,dir));
  }
  drawLinks();
  if (chartAnchor) plots();
}

async function refresh() {
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  const timeout = setTimeout(() => controller.abort(), 14000);
  $('#refreshButton').classList.add('loading');
  try {
    const response = await fetch('/api/traffic/' + period, {signal: controller.signal});
    if (!response.ok) throw new Error();
    const next = await response.json();
    if (pending !== controller) return;
    const series = next.series;
    series.pods = combine(series, ['amule','qbittorrent']);
    fillIdleEntries(series);
    for (const [group,keys] of Object.entries(entryGroups)) series[group] = combine(series, keys);
    series.traefik = combine(series, ['internal','external']);
    data = next;
    const monitored = [...Object.keys(points), ...Object.keys(dnsPoints)];
    const n = monitored.filter(key => chartFields(key).every(dir => current(key,dir) != null)).length;
    const live = n === monitored.length;
    $('#live').textContent = live ? 'En directo' : n ? 'Datos parciales' : 'Sin datos';
    $('#live').className = live ? 'ok' : '';
    $('#updated').textContent = timeText(next.end, true);
  } catch {
    if (pending !== controller) return;
    data = undefined;
    $('#live').textContent = 'Sin conexión';
    $('#live').className = '';
    $('#updated').textContent = '';
  } finally {
    clearTimeout(timeout);
    if (pending === controller) {
      pending = null;
      $('#refreshButton').classList.remove('loading');
      update();
    }
  }
}

setupTheme();
build();
const resumeSpeed = location.pathname.startsWith('/wan/speed/');
const resumeWan = Object.keys(wanNames).find(key => location.pathname === (resumeSpeed ? '/wan/speed/' : '/wan/') + key);
if (resumeWan) {
  history.replaceState(null, '', '/');
  const targets = resumeSpeed ? wanLines : wanTargets;
  showChart($(targets['pppoe-movistar'] === resumeWan ? '#fiber' : '#backup'));
  openWan(resumeWan, resumeSpeed);
}
// Polling is shared by traffic and the cluster inventory (inventory.js).
