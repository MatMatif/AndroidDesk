'use strict';
const $ = (s) => document.querySelector(s);
const bridge = window.AndroidDesk; // présent seulement dans l'appli de la tablette

let version = null;
let gamesKey = '';
let soundsKey = '';
let volumeBusy = 0;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function icon(id) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#' + id);
  svg.appendChild(use);
  return svg;
}

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-AndroidDesk': '1' },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error(path + ' : ' + r.status);
  return r.json();
}

function setOnline(on) {
  document.body.classList.toggle('offline', !on);
  const s = $('#status');
  s.className = 'badge ' + (on ? 'on' : 'off');
  s.title = on ? 'Connecté en USB' : 'PC déconnecté';
}

// ---------------------------------------------------------------- jeux
function renderGames(games) {
  const box = $('#games');
  box.replaceChildren();
  for (const g of games) {
    // div et non button : dans la WebView de la tablette, un button en flex n'étire pas ses enfants.
    const t = el('div', 'tile');
    t.dataset.appid = g.appid;
    const art = el('div', 'art', g.name.charAt(0).toUpperCase());
    const img = new Image();
    img.onload = () => art.replaceChildren(img);
    img.src = '/api/cover/' + g.appid;
    t.append(art, el('div', 'name', g.name));
    t.onclick = () => launch(t, g.appid);
    box.append(t);
  }
  if (!games.length) box.append(el('div', 'empty', 'Aucun jeu Steam installé trouvé sur le PC.'));
  const add = el('div', 'tile add');
  add.append(icon('i-plus'), el('span', null, 'Choisir'));
  add.onclick = chooseGames;
  box.append(add);
}

async function launch(tile, appid) {
  if (tile.querySelector('.flag')) return;
  const flag = el('span', 'flag', 'Lancement…');
  tile.append(flag);
  setTimeout(() => { if (flag.textContent === 'Lancement…') flag.remove(); }, 15000);
  try { await api('/api/launch', { appid }); } catch (e) { flag.remove(); }
}

function markRunning(appid) {
  for (const t of document.querySelectorAll('#games .tile[data-appid]')) {
    const on = Number(t.dataset.appid) === appid;
    t.classList.toggle('running', on);
    let flag = t.querySelector('.flag');
    if (on) {
      if (!flag) t.append(flag = el('span', 'flag'));
      flag.textContent = 'En cours';
    } else if (flag && flag.textContent === 'En cours') {
      flag.remove();
    }
  }
}

async function chooseGames() {
  let all;
  try { all = await api('/api/games/all'); } catch (e) { return; }
  const none = !all.some((g) => g.selected);
  const rows = all.map((g) => {
    const row = el('label', 'row');
    const cb = el('input');
    cb.type = 'checkbox';
    cb.value = g.appid;
    cb.checked = none || g.selected;
    row.append(cb, el('span', null, g.name));
    return row;
  });
  openModal('Jeux affichés sur la tablette', rows, [
    ['Annuler', closeModal],
    ['Enregistrer', async () => {
      const picked = rows.map((r) => r.firstChild).filter((c) => c.checked).map((c) => Number(c.value));
      // Tout coché = « tout afficher », y compris les jeux installés plus tard.
      await api('/api/selection', { appids: picked.length === all.length ? [] : picked });
      closeModal();
      poll();
    }, true],
  ]);
}

// ---------------------------------------------------------------- soundboard
function renderSounds(sounds) {
  const box = $('#pads');
  box.replaceChildren();
  sounds.forEach((s, i) => {
    const p = el('div', 'pad c' + (i % 5));
    p.dataset.file = s.file;
    p.append(icon('i-music'), el('span', null, s.name));
    p.onclick = () => {
      p.classList.add('playing');
      api('/api/sound/play', { file: s.file }).catch(() => p.classList.remove('playing'));
    };
    box.append(p);
  });
  const add = el('div', 'tile add');
  add.append(icon('i-folder'), el('span', null, 'Ajouter des sons'));
  add.onclick = () => {
    api('/api/sounds/open-folder', {});
    openModal('Ajouter des sons', [el('p', 'row', 'Le dossier des sons vient de s\'ouvrir sur le PC. Dépose-y des fichiers MP3 ou WAV : ils apparaissent ici tout seuls.')], [['OK', closeModal, true]]);
  };
  box.append(add);
}

function markPlaying(playing) {
  for (const p of document.querySelectorAll('.pad')) {
    p.classList.toggle('playing', playing.includes(p.dataset.file));
  }
}

$('#stop').onclick = () => api('/api/sound/stop', {}).then(poll);
$('#volume').oninput = (e) => {
  const v = Number(e.target.value);
  $('#volume-out').textContent = v + ' %';
  clearTimeout(volumeBusy);
  volumeBusy = setTimeout(() => { api('/api/volume', { volume: v }); volumeBusy = 0; }, 150);
};

// ---------------------------------------------------------------- réglages
function openModal(title, nodes, actions) {
  $('#modal-title').textContent = title;
  $('#modal-body').replaceChildren(...nodes);
  $('#modal-actions').replaceChildren(...actions.map(([label, fn, main]) => {
    const b = el('button', 'btn' + (main ? ' main' : ''), label);
    b.onclick = fn;
    return b;
  }));
  $('#modal').hidden = false;
}
function closeModal() { $('#modal').hidden = true; }
$('#modal').onclick = (e) => { if (e.target.id === 'modal') closeModal(); };

function menuRow(label, fn) {
  const b = el('button', 'row', label);
  b.onclick = fn;
  return b;
}

$('#gear').onclick = () => {
  const dark = document.body.dataset.theme === 'dark';
  const rows = [
    menuRow('Choisir les jeux affichés', chooseGames),
    menuRow(dark ? 'Passer au thème clair' : 'Passer au thème sombre', async () => {
      await api('/api/theme', { theme: dark ? 'light' : 'dark' });
      closeModal();
      poll();
    }),
  ];
  if (bridge) {
    rows.push(menuRow('Applis Android', showApps));
    rows.push(menuRow('Réglages Android', () => bridge.openSettings()));
  }
  openModal('Réglages', rows, [['Fermer', closeModal]]);
};

function showApps() {
  const apps = JSON.parse(bridge.listApps());
  const rows = apps.map((a) => menuRow(a.label, () => bridge.launchApp(a.pkg)));
  openModal('Applis Android', rows, [['Fermer', closeModal]]);
}

// ---------------------------------------------------------------- onglets
for (const b of document.querySelectorAll('.tabs button')) {
  b.onclick = () => {
    for (const o of document.querySelectorAll('.tabs button')) o.classList.toggle('on', o === b);
    $('#games').hidden = b.dataset.tab !== 'games';
    $('#sounds').hidden = b.dataset.tab !== 'sounds';
    $('#perf').hidden = b.dataset.tab !== 'perf';
    if (b.dataset.tab === 'perf') pollPerf();
  };
}

// ---------------------------------------------------------------- synchro
async function poll() {
  let s;
  try { s = await api('/api/state'); } catch (e) { setOnline(false); return; }
  setOnline(true);
  if (version === null) version = s.version;
  else if (version !== s.version) { location.reload(); return; } // le programme PC a redémarré
  document.body.dataset.theme = s.theme;
  const gk = JSON.stringify(s.games);
  if (gk !== gamesKey) { gamesKey = gk; renderGames(s.games); }
  const sk = JSON.stringify(s.sounds);
  if (sk !== soundsKey) { soundsKey = sk; renderSounds(s.sounds); }
  markRunning(s.running);
  markPlaying(s.playing);
  renderTop(s.perf);
  if (!$('#perf').hidden) pollPerf();
  $('#output').textContent = s.cable ? 'Sortie : PC et micro (Discord)' : 'Sortie : PC seulement';
  if (!volumeBusy && document.activeElement !== $('#volume')) {
    $('#volume').value = s.volume;
    $('#volume-out').textContent = s.volume + ' %';
  }
}
document.addEventListener('contextmenu', (e) => e.preventDefault());
poll();
setInterval(poll, 1500);
