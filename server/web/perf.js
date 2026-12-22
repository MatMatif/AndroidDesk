'use strict';
// Barre du haut et page Perfs. Utilise $, el et api d'app.js.

const LIMITS = { cpu: [80, 90], gpu: [75, 85], disk: [50, 60] }; // °C : orange, rouge
const nf = (v, d = 0) => v == null ? '–' : v.toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (v) => v == null ? '–' : nf(v) + ' %';

function heat(node, value, kind) {
  const [warm, hot] = LIMITS[kind];
  node.classList.toggle('warm', value != null && value >= warm && value < hot);
  node.classList.toggle('hot', value != null && value >= hot);
}

function renderTop(p) {
  if (!p) return;
  for (const n of document.querySelectorAll('#top [data-v]')) {
    const key = n.dataset.v;
    const v = p[key];
    if (key.endsWith('_temp')) {
      n.textContent = v == null ? '' : nf(v) + '°';
      heat(n, v, key.slice(0, 3));
    } else {
      n.textContent = pct(v);
    }
  }
}

// ---------------------------------------------------------------- briques
function div(cls, ...children) {
  const d = el('div', cls);
  d.append(...children.filter((c) => c != null));
  return d;
}
function panel(cls, title, sub, ...children) {
  return div('panel ' + cls, div('head', el('span', null, title), el('span', 'sub', sub)), ...children);
}
function line(label, value) {
  return div('line', el('span', null, label), el('b', null, value));
}
function gauge(percent) {
  const fill = el('div');
  fill.style.width = Math.max(0, Math.min(100, percent)) + '%';
  return div('gauge', fill);
}
function chart(series, max) {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'chart');
  svg.setAttribute('viewBox', '0 0 59 100');
  svg.setAttribute('preserveAspectRatio', 'none');
  series.forEach((values, i) => {
    if (!values.length) return;
    const offset = 60 - values.length;
    const pts = values.map((v, x) => (x + offset) + ',' + (100 - 100 * Math.min(v, max) / max).toFixed(1));
    if (i === 0) {
      const area = document.createElementNS(NS, 'polygon');
      area.setAttribute('points', offset + ',100 ' + pts.join(' ') + ' 59,100');
      svg.append(area);
    }
    const l = document.createElementNS(NS, 'polyline');
    l.setAttribute('points', pts.join(' '));
    if (i) l.setAttribute('class', 'second');
    svg.append(l);
  });
  return svg;
}
function hero(load, temp, kind, detail) {
  const t = el('span', 'temp', temp == null ? '' : nf(temp) + ' °C');
  heat(t, temp, kind);
  return div('hero', el('span', 'big', pct(load)), div('side', t, el('span', 'sub', detail)));
}

function bytes(v) {
  if (v >= 1048576) return nf(v / 1048576, 1) + ' Mo/s';
  return nf(v / 1024) + ' Ko/s';
}
const bits = (v) => v >= 125000 ? nf(v * 8 / 1e6, 1) + ' Mbit/s' : nf(v * 8 / 1e3) + ' kbit/s';
const go = (v, d = 1) => v == null ? '–' : nf(v, d) + ' Go';

function uptime(s) {
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? d + ' j ' + h + ' h' : h + ' h ' + String(m).padStart(2, '0');
}

// ---------------------------------------------------------------- panneaux
function cpuPanel(c, history) {
  const cores = div('cores', ...c.cores.map((v) => {
    const bar = el('div');
    bar.style.height = Math.max(3, v) + '%';
    return div('core', bar);
  }));
  const detail = (c.ghz ? nf(c.ghz, 2) + ' GHz' : 'base ' + nf(c.base_ghz, 2) + ' GHz') +
    (c.power ? ', ' + nf(c.power) + ' W' : '');
  return panel('cpu span3', 'Processeur', c.name.replace(/\s+\d+-Core Processor$/, ''),
    hero(c.load, c.temp, 'cpu', detail),
    chart([history], 100),
    cores,
    div('pairs',
      line('Cœurs / threads', (c.physical || '–') + ' / ' + (c.logical || '–')),
      line('Processus', nf(c.processes)),
      line('Vitesse de base', nf(c.base_ghz, 2) + ' GHz'),
      line('Threads actifs', nf(c.threads)),
      line('Allumé depuis', uptime(c.uptime)),
      line('Handles', nf(c.handles))),
    c.fans.length ? line('Ventilateurs (tr/min)', c.fans.map((f) => nf(f)).join(' / ')) : null);
}

function gpuPanel(g, history, igpu) {
  if (!g) return panel('gpu span3', 'Carte graphique', '', el('p', 'sub', 'Aucune mesure : nvidia-smi ne répond pas.'));
  const vram = g.mem_total ? 100 * g.mem_used / g.mem_total : 0;
  return panel('gpu span3', 'Carte graphique', g.name,
    hero(g.load, g.temp, 'gpu', (g.clock ? nf(g.clock / 1000, 2) + ' GHz' : '') + (g.power ? ', ' + nf(g.power) + ' W' : '')),
    chart([history], 100),
    line('Mémoire vidéo', nf(g.mem_used / 1024, 1) + ' sur ' + nf(g.mem_total / 1024) + ' Go'),
    gauge(vram),
    div('pairs',
      line('Ventilateurs', pct(g.fan)),
      line('Limite de puissance', g.power_limit ? nf(g.power_limit) + ' W' : '–'),
      line('Horloge mémoire', g.mem_clock ? nf(g.mem_clock) + ' MHz' : '–'),
      line('Encodage vidéo', pct(g.encoder)),
      line('Pilote', g.driver),
      line('Décodage vidéo', pct(g.decoder))),
    igpu == null ? null : line('Puce intégrée AMD', pct(igpu)));
}

function ramPanel(r, history) {
  return panel('ram span2', 'Mémoire', (r.sticks ? r.sticks + ' barrettes' : '') + (r.mts ? ', ' + r.mts + ' MT/s' : ''),
    div('hero', el('span', 'mid', go(r.used)), el('span', 'sub', 'sur ' + go(r.total) + ' (' + pct(r.percent) + ')')),
    gauge(r.percent),
    chart([history], 100),
    line('Disponible', go(r.available)),
    line('En cache', go(r.cached)),
    line('Validée', nf(r.commit, 1) + ' sur ' + go(r.commit_limit)),
    line('Réserve paginée', go(r.paged, 2)),
    line('Réserve non paginée', go(r.nonpaged, 2)));
}

function diskPanel(disks) {
  const rows = disks.map((d) => {
    const temp = el('span', 'temp', d.temp == null ? '' : nf(d.temp) + '°');
    heat(temp, d.temp, 'disk');
    const v = d.volumes;
    const used = v.reduce((a, x) => a + x.used, 0), total = v.reduce((a, x) => a + x.total, 0);
    const name = v.length ? v.map((x) => x.letter).join(' ') : d.model;
    const type = d.type === 'SSD' || d.type === 'HDD' ? d.type : '';
    const busy = d.read > 51200 || d.write > 51200;
    return div('disk',
      div('line', el('span', 'letter', name), el('span', 'sub grow', type), temp,
        el('b', null, total ? nf(total - used) + ' Go libres' : '–')),
      gauge(total ? 100 * used / total : 0),
      el('div', 'io' + (busy ? ' busy' : ''), 'Lecture ' + bytes(d.read) + ', écriture ' + bytes(d.write)));
  });
  return panel('disks span2', 'Disques', disks.length + ' disques', ...rows);
}

function netPanel(nics, down, up) {
  if (!nics.length) return panel('net span2', 'Réseau', '', el('p', 'sub', 'Aucune carte réseau active.'));
  const n = nics[0];
  const max = Math.max(125000, ...down, ...up);
  return panel('net span2', 'Réseau', n.name + (n.speed ? ', ' + nf(n.speed / 1000, n.speed % 1000 ? 1 : 0) + ' Gbit/s' : ''),
    div('line big-line down', el('span', null, 'Réception'), el('b', null, bits(n.down))),
    div('line big-line up', el('span', null, 'Envoi'), el('b', null, bits(n.up))),
    chart([down, up], max),
    line('Échelle du graphique', bits(max)),
    line('Adresse IP', n.ip || '–'),
    line('Reçu depuis le démarrage', go(n.received)),
    line('Envoyé depuis le démarrage', go(n.sent)));
}

let perfBusy = false;
async function pollPerf() {
  if (perfBusy) return;
  perfBusy = true;
  try {
    const d = await api('/api/perf');
    if (!d.cpu) {
      $('#perf').replaceChildren(el('p', 'empty', 'Première mesure en cours…'));
      return;
    }
    const h = d.history;
    $('#perf').replaceChildren(
      cpuPanel(d.cpu, h.cpu), gpuPanel(d.gpu, h.gpu, d.igpu),
      ramPanel(d.ram, h.ram), diskPanel(d.disks), netPanel(d.nics, h.down, h.up));
  } catch (e) {
    // setOnline d'app.js signale déjà la coupure.
  } finally {
    perfBusy = false;
  }
}
