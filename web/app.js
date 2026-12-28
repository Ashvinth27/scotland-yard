'use strict';
const $ = id => document.getElementById(id), NS = 'http://www.w3.org/2000/svg';
const token = document.querySelector('meta[name="game-token"]').content;
const W = 1152, H = 864, MIN_VIEW = 260, TRANSPORTS = ['TAXI', 'BUS', 'METRO'];

let layout = null, texts = null, game = null, side = 'HUMAN_DETECTIVES', difficulty = 'EASY';
let selected = null, ticket = null, busy = false, resumable = null;
const hidden = new Set();          // Kinds of route switched off in the panel.
let advice = '';                   // Text of the hint on show.
let coach = null;                  // Tutorial step, or null outside the tutorial.
let replay = null, replayTimer;    // Round shown after the match ends.
let run = 0;                       // Bumped to cancel any AI loop still in flight.
let focusedReveal = null, noticeTimer;
let spottedTimer, holdUntil = 0;   // The AI waits this long, so a sighting can be read.
const stations = new Map(), tokens = new Map();

// ----------------------------------------------------------------- settings --
const STORE = 'scotland-yard-settings-3';   // Renamed when the defaults changed.
const settings = {};
function loadSettings() {
  for (const [key, , , initial] of texts.settings) settings[key] = initial;
  try {
    const saved = JSON.parse(localStorage.getItem(STORE)) || {};
    for (const key in settings) if (typeof saved[key] === 'boolean') settings[key] = saved[key];
  } catch { /* Private windows and damaged entries fall back to the defaults. */ }
  document.body.classList.toggle('calm', settings.calm);
}
function setSetting(key, value) {
  settings[key] = value;
  try { localStorage.setItem(STORE, JSON.stringify(settings)); } catch { /* Still applies to this visit. */ }
  document.body.classList.toggle('calm', settings.calm);
  if ($('settings').open) showSettings();
  if (game) play();
}

// ------------------------------------------------------------------ helpers --
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const title = t => t[0] + t.slice(1).toLowerCase(), lower = t => t.toLowerCase();
const icon = t => `<svg class="icon" aria-hidden="true"><use href="#i-${t}"/></svg>`;
const line = (t, extra = '') => `<svg class="icon line-icon ${extra}" aria-hidden="true"><use href="#i-${t}"/></svg>`;
const wait = ms => new Promise(r => setTimeout(r, ms));
const small = () => matchMedia('(max-width:860px)').matches;
const calm = () => document.hidden || settings.calm || matchMedia('(prefers-reduced-motion:reduce)').matches;
const mark = id => id === 'mr_x' ? 'X' : id.slice(-1);
const nameOf = id => id === 'mr_x' ? 'Mr. X' : game.detectives.find(d => d.id === id)?.name || id;
const shortName = id => nameOf(id).replace('Inspector ', '');
const place = id => layout.nodes[id]?.name || 'Station';
function svg(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}
/** Replace a section only when it changed, keeping keyboard focus where it was. */
function render(id, html) {
  const box = $(id);
  if (box._html === html) return;   // Unchanged sections keep scroll, focus and hover.
  const key = box.contains(document.activeElement) && document.activeElement.dataset.key;
  box._html = html;
  box.innerHTML = html;
  if (key) box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus({preventScroll: true});
}
function announce(text) { $('live').textContent = text; }
function notice(text, {action, label, kind = '', sticky = false} = {}) {
  clearTimeout(noticeTimer);
  $('notice').className = 'notice ' + kind;
  $('notice-text').textContent = text;
  $('notice-action').hidden = !action;
  $('notice-action').textContent = label || '';
  $('notice-action').onclick = () => { $('notice').hidden = true; action(); };
  $('notice').hidden = false;
  announce(text);
  if (!sticky) noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 4500);
}

// ------------------------------------------------------------------- server --
async function request(path, data) {
  let response;
  try {
    response = await fetch(path, data === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Game-Token': token}, body: JSON.stringify(data)});
  } catch { throw Object.assign(Error('Lost contact with the game. Is it still running in the terminal?'), {offline: true}); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(Error(body.error || 'Something went wrong.'), {status: response.status, state: body.state});
  return body;
}
/** Every failure leaves a way forward: refresh the board, reconnect or reload. */
function recover(error) {
  busy = false;
  if (error.state) { notice(error.message); accept(error.state); play(); advance(++run); return; }
  if (error.status === 403) notice(error.message, {action: () => location.reload(), label: 'Reload', sticky: true});
  else if (error.offline || error.status >= 500) notice(error.message, {action: sync, label: 'Try again', sticky: true, kind: 'failed'});
  else notice(error.message);
  if (game) play();
}
async function sync() {
  const mine = ++run;
  try {
    const state = await request('/api/state');
    if (mine !== run) return;
    busy = false;
    if (!state.started) { game = null; resumable = null; menu(); return; }
    side = state.mode; difficulty = state.difficulty;
    accept(state, true); play(); frameTurn(); advance(mine);
  } catch (e) { if (mine === run) recover(e); }
}
/** Mr. X surfaces: a large message over the map and a pulse on the station. */
function spot(s) {
  const box = $('spotted');
  clearTimeout(spottedTimer);
  box.innerHTML = `${line('eye')}<div><strong>${esc(s.title)}</strong><span>${esc(s.text)}</span></div>`;
  box.className = `spotted${side === 'HUMAN_MR_X' ? ' alarm' : ''}${layout.nodes[s.station].y < H * .4 ? ' low' : ''}`;   // Never over the station itself.
  box.hidden = false;
  holdUntil = performance.now() + (settings.fastAi ? 1800 : 2600);
  spottedTimer = setTimeout(unspot, 6000);
  if (!whole) fit();
  announce(`${s.title} ${s.text}`);
}
function unspot() {
  clearTimeout(spottedTimer);
  $('spotted').hidden = true; holdUntil = 0;
  if (game) drawReveals();
}
const held = () => Math.max(0, holdUntil - performance.now());
function accept(next, quiet = false) {
  const before = quiet ? null : game;
  game = next; selected = ticket = null; advice = '';
  if (game.over || quiet) unspot();
  if (game.over) { coach = null; replay = game.recap ? game.recap.rounds.length - 1 : null; hidden.clear(); focusedReveal = null; $('notice').hidden = true; announce(game.recap?.story || game.reason); return; }
  replay = null;
  if (!before) return;
  const fresh = game.reveals.length > before.reveals.length && game.reveals.at(-1);
  if (fresh) {
    focusedReveal = fresh[0];
    spot(game.sighting);
    return;
  }
  if (game.round !== before.round) unspot();
  if (game.human && !(before.human && before.active === game.active)) {
    announce(`Round ${game.round}. ${nameOf(game.active)}, your turn. ${Object.keys(game.legal).length} destinations.`);
  }
}
async function start({restart = false, tutorial = false} = {}) {
  const mine = ++run;
  stopReplay();
  busy = true;
  try {
    const next = await request(restart ? '/api/restart' : '/api/new', tutorial ? {mode: 'HUMAN_DETECTIVES', difficulty: 'EASY'} : {mode: side, difficulty});
    if (mine !== run) return;
    busy = false; focusedReveal = null; hidden.clear(); coach = tutorial ? 0 : null;
    side = next.mode; difficulty = next.difficulty; resumable = null;
    tokens.forEach(t => t.remove()); tokens.clear();
    accept(next, true); play(); fit(false); frameTurn(false);
    scrollTo(0, 0); $('panel').scrollTop = 0;
    advance(mine);
  } catch (e) { if (mine === run) { recover(e); if (!game) menu(); } }
}
async function advance(mine) {
  while (mine === run && game && !game.over && !game.human) {
    await wait(Math.max(settings.fastAi ? 90 : 480, held()));
    if (mine !== run) return;
    try {
      const next = await request('/api/step', {version: game.version});
      if (mine !== run) return;
      accept(next); play();
    } catch (e) { if (mine === run) recover(e); return; }
  }
  if (small() && held()) {   // Phones zoom in only after the sighting was shown.
    await wait(held());
    if (mine === run) unspot();
  }
  if (mine === run) frameTurn();
}
async function confirmMove() {
  if (!selected || !ticket || busy) return;
  const mine = run;
  busy = true; play();
  try {
    const next = await request('/api/move', {destination: +selected, transport: ticket, version: game.version});
    if (mine !== run) return;
    if (coach != null) coach++;
    busy = false; accept(next); play(); advance(mine);   // advance() frames the next turn.
  } catch (e) { if (mine === run) recover(e); }
}
/** Legal rides now, without the kinds of route you have hidden. */
function open() {
  if (!game || game.over || !game.human) return {};
  if (!hidden.size) return game.legal;
  return Object.fromEntries(Object.entries(game.legal).map(([id, ts]) => [id, ts.filter(t => !hidden.has(t))]).filter(([, ts]) => ts.length));
}
/** The detective at this station, if they could move now instead. */
const swapAt = id => !game || game.over ? undefined : game.detectives.find(d => String(d.position) === String(id) && game.switch.includes(d.id))?.id;
async function switchTo(detective) {
  if (busy || !game?.switch?.includes(detective)) return;
  const mine = run;
  busy = true;
  try {
    const next = await request('/api/select', {detective, version: game.version});
    if (mine !== run) return;
    busy = false; accept(next); play(); frameTurn();
  } catch (e) { if (mine === run) recover(e); }
}
async function hint() {
  closeAll();
  if (busy || !game?.human) return;
  const mine = run;
  try {
    const h = await request('/api/hint', {version: game.version});
    if (mine !== run || busy) return;
    hidden.delete(h.transport); selected = String(h.station); ticket = h.transport; advice = h.text;
    play(); announce(h.text);
  } catch (e) { if (mine === run) recover(e); }
}
/** A map click. Clicking a chosen station again moves on to its next ticket. */
function tap(id) {
  const detective = swapAt(id);
  if (detective) { switchTo(detective); return; }
  const options = open()[id];
  if (!options) return;
  if (selected !== String(id)) { pick(id, options[0], options.length > 1); return; }
  if (options.length > 1) pick(id, options[(options.indexOf(ticket) + 1) % options.length], true);
}
/** Choose a ride. One-click travel takes it at once, unless there are tickets to pick from. */
function pick(id, by, choosing = false) {
  if (busy || !open()[id]?.includes(by)) return;
  selected = String(id); ticket = by; advice = '';
  if (settings.oneClick && !choosing) { confirmMove(); return; }
  play();
  announce(`${title(by)} to ${id}, ${place(id)}, selected.`);
}
function cancel() {
  if (busy) return;
  if (selected) { selected = ticket = null; advice = ''; } else if (hidden.size) hidden.clear(); else return;
  play();
}
/** Hide or show one kind of route, or show everything. */
function toggleRoute(t) {
  if (!t) hidden.clear(); else if (!hidden.delete(t)) hidden.add(t);
  selected = ticket = null; advice = ''; play();
}

// -------------------------------------------------------------------- menu --
function screen(name) {
  document.body.dataset.screen = name;
  $('menu').hidden = name !== 'menu'; $('game').hidden = name === 'menu';
}
function menu() {
  const choose = (kind, value, current, inner, extra = '') => `<button class="btn ${extra}" data-key="${value}" data-${kind}="${value}" aria-pressed="${current === value}">${inner}</button>`;
  render('menu', `<div class="menu-side"><div><h1>Scotland<br> Yard</h1><p class="intro">${esc(texts.intro)}</p></div>
    <section aria-labelledby="as"><h3 id="as">Play as</h3><div class="sides">${Object.entries(texts.sides).map(([v, [name, text]]) => choose('side', v, side, `<strong>${name}</strong><span>${text}</span>`, 'side')).join('')}</div></section>
    <section aria-labelledby="level"><h3 id="level">Difficulty</h3><div class="row even">${Object.keys(texts.difficulties).map(d => choose('diff', d, difficulty, title(d))).join('')}</div><p class="muted">${texts.difficulties[difficulty]}</p></section>
    <button class="btn cream big" data-key="start" data-action="start">Start the chase</button>
    <div class="row">${resumable ? `<button class="btn" data-key="resume" data-action="resume">Resume round ${resumable}</button>` : ''}<button class="btn" data-key="learn" data-action="learn">Learn in 3 moves</button><button class="btn" data-key="rules" data-action="rules">Rules</button><button class="btn" data-key="settings" data-action="settings">Settings</button></div></div>
    <div class="city"><img src="/city.jpg" alt="New Veridian at night, with three detective pieces on the network"></div>`);
  screen('menu');
}

// ------------------------------------------------------------------- panels --
const piece = (id, extra = '') => `<span class="piece ${id} ${extra}" aria-hidden="true">${mark(id)}</span>`;
function play() {
  screen(game.over ? 'over' : 'play');
  $('panel').className = 'panel ' + (game.over ? 'result' : 'playing');
  render('round', `<strong>Round ${game.round} of ${game.maxRounds}</strong><span class="${game.warning ? 'soon' : ''}">${game.nextReveal}</span>`);
  drawTrail();
  if (game.over) drawResult(); else drawTurn();
  if ($('details').open) drawDetails();
  if ($('options').open) drawOptions();
  drawMap();
}
/** The move panel: who moves, where to, what it costs, and one button to confirm. */
function drawTurn() {
  const me = game.active, legal = open(), here = me === 'mr_x' ? game.x : game.detectives.find(d => d.id === me)?.position;
  const lesson = coach == null ? '' : texts.tutorial[Math.min(coach, 3)];
  render('coach', lesson && (game.human || coach >= 3) ? `<div class="coach"><p>${esc(lesson)}</p>${coach >= 3 ? '<button class="btn" data-key="coach" data-action="coach-done">Keep playing</button>' : ''}</div>` : game.warning ? `<p class="warn">${line('eye')}<span>${esc(game.warning)}</span></p>` : '');
  const at = me !== 'mr_x' ? `You are at station ${here}.` : game.reveals.at(-1)?.[1] === here ? `They saw you at ${here}.` : `You are hidden at ${here}.`;
  render('turn', `<div class="turn">${piece(me, 'large')}<div><h2>${game.human ? `Move ${esc(shortName(me))}` : `${esc(shortName(me))} is moving…`}</h2>${game.human ? `<p>${at} Where to?</p>` : ''}</div></div>
    ${game.switch.length ? `<div class="swap" role="group" aria-label="Move another detective first"><span>or move</span>${game.switch.map(id => `<button class="btn" data-key="swap${id}" data-swap="${id}">${piece(id)}${esc(shortName(id))}</button>`).join('')}</div>` : ''}`);
  const rides = TRANSPORTS.flatMap(t => Object.keys(legal).filter(id => legal[id].includes(t)).map(id => [id, t]));
  render('moves', !game.human ? '' : rides.length ? `<div class="dests" role="group" aria-label="Where you can go">${rides.map(([id, t]) =>
    `<button class="btn dest" data-key="d${id}${t}" data-dest="${id}" data-ticket="${t}" aria-pressed="${selected === id && ticket === t}" aria-label="${title(t)} to ${id}, ${esc(place(id))}">${icon(t)}${title(t)} → ${id}</button>`).join('')}</div>`
    : '<p>The rides from here are hidden.</p><button class="btn" data-key="clear" data-route="">Show all rides</button>');
  render('tip', advice ? `<p class="advice">${esc(advice)}</p>` : settings.suspects && game.tip ? `<p>${esc(game.tip)}</p>` : '');
  const mine = side === 'HUMAN_MR_X' ? {tickets: game.mrXTickets} : game.detectives.find(d => d.id === me) || game.detectives[0];
  render('tickets', `<span>Tickets left</span>${purse(mine.tickets)}`);
  render('go', game.human && selected ? `<p class="choice">${title(ticket)} → ${selected}, ${esc(place(selected))}</p><button class="btn cream big" data-key="go" data-action="move" ${busy ? 'disabled' : ''}>${busy ? 'Moving…' : 'Confirm Move'}</button>` : '');
}
const purse = tickets => `<span class="purse">${TRANSPORTS.map(t => `<span class="${tickets[t] ? '' : 'none'}" role="img" aria-label="${tickets[t] ?? 0} ${lower(t)}">${icon(t)}${tickets[t] ?? 0}</span>`).join('')}</span>`;
function drawResult() {
  const won = (game.winner === 'MR_X') === (side === 'HUMAN_MR_X'), r = game.recap, last = r ? r.rounds.length - 1 : 0;
  render('coach', ''); render('tip', '');
  render('turn', `<p class="verdict">${won ? 'You win!' : 'You lose this one.'}</p><h2>${esc(r?.title || (game.winner === 'MR_X' ? 'Mr. X got away' : 'Mr. X is caught'))}</h2><p class="story">${esc(r?.story || game.reason)}</p>`);
  render('go', `<button class="btn big dark" data-key="again" data-action="again">Play again</button><div class="row even"><button class="btn outline" data-key="switch" data-action="switch">Switch sides</button><button class="btn outline" data-key="menu" data-action="menu">Main menu</button></div>`);
  render('moves', r ? `<h3>Replay the chase</h3><div class="replay"><button class="btn dark" data-key="replay" data-action="replay" aria-label="${replayTimer ? 'Pause' : 'Play'} the replay"><svg class="play-icon" viewBox="0 0 18 18" aria-hidden="true"><path d="${replayTimer ? 'M4 2h4v14H4zM10 2h4v14h-4z' : 'M4 2l12 7-12 7z'}"/></svg></button><input type="range" id="scrub" min="0" max="${last}" aria-label="Round"><output id="scrubbed"></output></div>` : '');
  if ($('scrub')) { $('scrub').value = replay; $('scrubbed').textContent = replay ? 'Round ' + replay : 'Start'; }
  render('tickets', '');
}
function stopReplay() { clearInterval(replayTimer); replayTimer = 0; }
function showRound(r) { replay = Math.max(0, Math.min(game.recap.rounds.length - 1, r)); drawResult(); drawMap(); }

// ----------------------------------------------------------------- dialogs --
/** Open one dialog, closing any other. */
function show(id) {
  document.querySelectorAll('dialog[open]').forEach(d => { if (d.id !== id) d.close(); });
  if (!$(id).open) $(id).showModal();
}
const closeAll = () => document.querySelectorAll('dialog[open]').forEach(d => d.close());
function showHelp() {
  render('help', `<h2 id="help-title">How to move</h2><ol class="steps">${texts.help[side].map(s => `<li>${esc(s)}</li>`).join('')}</ol>
    <div class="row even">${game?.human && !game.over ? '<button class="btn" data-key="hint" data-action="hint">Suggest a move</button>' : ''}<button class="btn" data-key="rules" data-action="rules">Full rules</button></div>
    <button class="btn cream big" data-key="ok" data-close autofocus>Got it</button>`);
  show('help');
}
/** Everything that isn't your next move. */
function drawOptions() {
  render('options', `<h2 id="options-title">Menu</h2><div class="list">${game.over ? '' : '<button class="btn cream" data-key="back" data-close autofocus>Keep playing</button>'}
    <button class="btn" data-key="details" data-action="details">Match details</button><button class="btn" data-key="settings" data-action="settings">Settings</button>
    <button class="btn" data-key="again" data-action="restart">Restart match</button><button class="btn" data-key="menu" data-action="menu">Leave to main menu</button></div>
    ${game.over ? '' : `<section><h3>Show on the map</h3><div class="row even filters">${TRANSPORTS.map(t => `<button class="btn" data-key="route${t}" data-route="${t}" aria-pressed="${!hidden.has(t)}">${icon(t)}${title(t)}</button>`).join('')}</div></section>`}
    <section><h3>Zoom</h3><div class="row even"><button class="btn" data-key="in" data-action="zoom-in">Zoom in</button><button class="btn" data-key="out" data-action="zoom-out">Zoom out</button><button class="btn" data-key="fit" data-action="fit">Whole map</button></div></section>`);
}
function optionBars(e) {
  const scores = e.options.map(o => o.score), low = Math.min(...scores), high = Math.max(...scores);
  return e.options.slice(0, 4).map(o => `<div class="option">${icon(o.transport)}<strong>${o.station}</strong><svg class="bar" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true"><rect class="track" width="100" height="8"/><rect class="fill" width="${high === low ? 100 : 15 + 85 * (o.score - low) / (high - low)}" height="8"/></svg><span>${o.score.toLocaleString('en').replace('-', '−')}</span></div>`).join('');
}
/** One round of Mr. X's journey. A cream stub shows its sighting on the map. */
function stubs() {
  const used = new Map(game.log), seen = new Map(game.reveals);
  return Array.from({length: game.maxRounds}, (_, i) => {
    const r = i + 1, t = used.get(r), at = seen.get(r), shows = game.revealRounds.includes(r);
    const label = `Round ${r}: ${t ? lower(t) : 'not played'}${at ? `, seen at ${at}, ${place(at)}` : shows && !t ? ', reveal' : ''}`;
    if (at) return `<li class="seen ${focusedReveal === r ? 'hot' : ''}"><button data-key="l${r}" data-reveal="${r}" title="Show on map" aria-label="${esc(label)}. Show on map">${r}<b>${icon(t)}${at}</b></button></li>`;
    return `<li class="${t ? 'used' : r === game.round && !game.over ? 'now' : ''}" title="${label}" aria-label="${label}">${r}${t ? icon(t) : shows ? line('eye') : ''}</li>`;
  });
}
/** The latest rides, under the map. Match details lists all twenty rounds. */
function drawTrail() {
  const played = game.log.length, mine = side === 'HUMAN_MR_X';
  render('recent', `<div class="recent-head"><b>${mine ? 'Your trail' : 'Mr. X’s trail'}</b><span>${game.sighting ? esc(game.sighting.last) : 'Not seen yet'}</span></div>
    <ol class="log mini" aria-label="Latest rounds">${stubs().slice(0, played).slice(small() ? -5 : -8).join('') || '<li class="none">No rides yet</li>'}</ol>
    <button class="btn" data-key="all" data-action="details">See all</button>`);
}
function drawDetails() {
  const mine = side === 'HUMAN_MR_X', e = game.explain, log = stubs().join('');
  const people = [{id: 'mr_x', position: game.x, tickets: game.mrXTickets}, ...game.detectives];
  const clue = mine ? game.clue.replace(/Mr\. X/g, 'you').replace(/^you/, 'You') : game.clue;
  render('details', `<h2 id="details-title">Match details</h2>
    <section><h3>Tickets Mr. X has used</h3><ol class="log">${log}</ol></section>
    <section><h3>Everyone’s tickets</h3>${people.map(p => `<div class="player">${piece(p.id)}<b>${esc(shortName(p.id))}</b><small>${p.position == null ? 'hidden' : `at ${p.position}`}</small>${purse(p.tickets)}</div>`).join('')}</section>
    ${settings.suspects && game.clue && !game.over ? `<section><h3>${mine ? 'Where they think you are' : 'Where Mr. X could be'}</h3><p>${esc(clue)}</p></section>` : ''}
    ${e ? `<section><h3>${esc(e.title)}</h3><p>${esc(e.why)}</p>${optionBars(e)}<p>${esc(e.detail)}</p></section>` : ''}
    <section><h3>Latest moves</h3><ul class="activity">${game.events.slice(-4).reverse().map(v => `<li>${esc(v)}</li>`).join('')}</ul></section>
    <button class="btn cream big" data-key="ok" data-close autofocus>Close</button>`);
}
function showRules() {
  $('rules').innerHTML = `<h2 id="rules-title">How to play</h2>${texts.rules.map(([h, p]) => `<section><h3>${h}</h3><p>${esc(p)}</p>${h === 'Tickets' ? `<div class="key">${TRANSPORTS.map(t => `<span>${icon(t)}${title(t)}</span>`).join('')}</div>` : ''}</section>`).join('')}
    <section><h3>Keyboard</h3><div class="key"><span><kbd>Tab</kbd> move</span><span><kbd>Enter</kbd> choose</span><span><kbd>Esc</kbd> cancel</span><span><kbd>H</kbd> suggest a move</span><span><kbd>I</kbd> match details</span><span><kbd>1</kbd>–<kbd>3</kbd> hide or show taxi, bus, metro</span><span><kbd>0</kbd> show all</span><span><kbd>B</kbd> suspects</span><span><kbd>C</kbd> one-click</span></div></section>
    <div class="row"><button class="btn cream" data-close autofocus>Got it</button><button class="btn" data-action="learn">Learn in 3 moves</button></div>`;
  show('rules');
}
function showSettings() {
  render('settings', `<h2 id="settings-title">Settings</h2>${texts.settings.map(([k, name, text]) => `<button class="toggle" role="switch" data-key="${k}" data-setting="${k}" aria-checked="${settings[k]}"><span><b>${name}</b><small>${text}</small></span><i class="switch" aria-hidden="true"></i></button>`).join('')}<div class="row"><button class="btn cream" data-key="done" data-close>Done</button></div>`);
  show('settings');
}
/** Ask before anything that throws away a match in progress. */
function guard(then) {
  const round = game && !game.over ? game.round : resumable;
  if (!round || round < 2) { then(); return; }   // Nothing much to lose in the opening round.
  $('confirm').innerHTML = `<h2 id="confirm-title">Leave this match?</h2><p>You are in round ${round}. A new match replaces it.</p><div class="row"><button class="btn cream" data-key="leave">Start new match</button><button class="btn" data-close autofocus>Keep playing</button></div>`;
  $('confirm').querySelector('[data-key=leave]').onclick = () => { $('confirm').close(); then(); };
  $('confirm').showModal();
}

// ---------------------------------------------------------------------- map --
function buildMap() {
  const served = {};
  for (const e of layout.edges) for (const id of [e.u, e.v]) (served[id] ||= new Set()).add(e.transport);
  for (const [id, n] of Object.entries(layout.nodes)) {
    const g = svg('g', {class: 'station', 'data-node': id, transform: `translate(${n.x} ${n.y})`});
    g.append(svg('circle', {class: 'halo', r: 21}), svg('ellipse', {class: 'drop', cx: 2, cy: 5, rx: 16, ry: 15}),
      svg('circle', {class: 'rim', cy: 2.6, r: 14.4}), svg('circle', {class: 'base', r: 14.4}));
    // One arc per network, so a glance shows where you can change.
    n.nets = TRANSPORTS.filter(t => served[id].has(t));
    const length = 2 * Math.PI * 12;
    n.nets.forEach((t, i) => g.append(svg('circle', {class: 'r-' + t, r: 12, fill: 'none', 'stroke-width': 4,
      'stroke-dasharray': `${length / n.nets.length} ${length}`, transform: `rotate(${-90 + i * 360 / n.nets.length})`})));
    g.append(svg('circle', {class: 'face', r: 10}), svg('text', {y: 4.2}, id));
    stations.set(id, g);
    $('stations').append(g);
  }
  // Every route, dull. The ones you can take now are lit in drawRoutes().
  const paths = t => layout.edges.filter(e => !t || e.transport === t).map(e => e.d).join('');
  for (const t of TRANSPORTS) $('network').append(svg('path', {class: `lane-case net-${t}`, d: paths(t)}));
  for (const t of TRANSPORTS) $('network').append(svg('path', {class: `lane ${t} net-${t}`, d: paths(t)}));
  $('network').append(svg('path', {class: 'lane-dots net-METRO', d: paths('METRO')}));
}
function drawMap() {
  if (!layout) return;
  const legal = open();
  for (const [id, g] of stations) {
    const can = !!legal[id], off = layout.nodes[id].nets.every(t => hidden.has(t));
    g.setAttribute('class', `station${can ? ' available' : ''}${selected === id ? ' selected' : ''}${off ? ' off' : ''}`);
    if (can) { g.setAttribute('role', 'button'); g.setAttribute('aria-label', `Station ${id}, ${place(id)}`); g.setAttribute('tabindex', '-1'); }
    else for (const a of ['role', 'aria-label', 'tabindex']) g.removeAttribute(a);
  }
  $('stations').classList.toggle('choosing', Object.keys(legal).length > 0);
  drawRoutes(legal); drawReveals(); drawSuspects(); drawTokens();
}
const lanes = (d, kind, wide) => [svg('path', {class: wide, d}), svg('path', {class: kind, d})];
function drawRoutes(legal) {
  const layer = $('highlights'); layer.replaceChildren();
  for (const t of TRANSPORTS) document.querySelectorAll(`#network .net-${t}`).forEach(p => p.classList.toggle('hidden', hidden.has(t)));
  if (game?.over && game.recap) {
    const rounds = game.recap.rounds;
    for (let r = 1; r <= replay; r++) {
      const [a, b] = [rounds[r - 1].x, rounds[r].x];
      const e = layout.edges.find(v => v.transport === rounds[r].transport && (v.u === a && v.v === b || v.u === b && v.v === a));
      if (e) layer.append(...lanes(e.d, 'trail', 'trail-case'));
    }
  }
  if (!Object.keys(legal).length) return;
  const from = game.active === 'mr_x' ? game.x : game.detectives.find(d => d.id === game.active).position;
  const open = layout.edges.map(e => ({...e, to: e.u === from ? e.v : e.v === from ? e.u : null})).filter(e => legal[e.to]?.includes(e.transport));
  for (const e of open) layer.append(svg('path', {class: 'lane-case', d: e.d}));
  for (const e of open) if (String(e.to) === selected && e.transport === ticket) layer.append(svg('path', {class: 'lane-pick', d: e.d}));
  for (const e of open) {
    layer.append(svg('path', {class: `lane ${e.transport}`, d: e.d}));
    if (e.transport === 'METRO') layer.append(svg('path', {class: 'lane-dots', d: e.d}));
  }
}
function tag(n, text, kind = '', dy = 30) {
  const width = 12 + text.length * 7.5;
  const g = svg('g', {class: 'tag ' + kind, transform: `translate(${Math.max(width / 2 + 6, Math.min(W - width / 2 - 6, n.x))} ${n.y - dy < 16 ? n.y + dy + 2 : n.y - dy})`});
  g.append(svg('rect', {x: -width / 2, y: -13, width, height: 19, rx: 3}), svg('text', {y: 2}, text));
  return g;
}
function drawReveals() {
  const layer = $('reveals'); layer.replaceChildren();
  if (!game) return;
  if (game.over && game.recap) {
    const visits = new Map(), seen = new Set(game.reveals.map(v => v[0]));
    game.recap.rounds.slice(0, replay + 1).forEach((f, r) => visits.set(f.x, [...(visits.get(f.x) || []), r]));
    for (const [id, rounds] of visits) layer.append(tag(layout.nodes[id], rounds.map(r => r || 'Start').join(', '), rounds.some(r => seen.has(r)) ? 'fact' : 'quiet', 42));
    return;
  }
  const spots = new Map();
  for (const [round, id] of game.reveals) spots.set(id, [...(spots.get(id) || []), round]);
  for (const [id, rounds] of spots) {
    const n = layout.nodes[id], g = svg('g', {class: rounds.includes(focusedReveal) ? 'hot' : '', role: 'img', 'aria-label': `Mr. X was seen at ${id} in round ${rounds.join(' and ')}`});
    const below = {x: n.x, y: n.y + 58};
    g.append(svg('circle', {class: 'sight', cx: n.x, cy: n.y, r: 19}), tag(below, 'Round ' + rounds.join(', '), 'fact'));
    if (!$('spotted').hidden && game.sighting?.station === id) for (const late of ['', ' late']) g.append(svg('circle', {class: 'ping' + late, cx: n.x, cy: n.y, r: 24}));
    layer.append(g);
  }
}
function drawSuspects() {
  const layer = $('suspects'); layer.replaceChildren();
  if (!game || game.over || !settings.suspects) return;
  // Before the first sighting nearly every station qualifies, which says nothing.
  if (game.suspects.length > 25) return;
  for (const [id, p] of game.suspects) {
    const n = layout.nodes[id], size = Math.min(p, .5), r = 20 + size * 18;
    layer.append(svg('circle', {class: 'suspect-ring', cx: n.x, cy: n.y, r, 'stroke-width': 4 + size * 12}));
    if (p >= .05) layer.append(tag(n, Math.round(p * 100) + '%', '', r + 7));
  }
}
function drawTokens() {
  let people = game ? [{id: 'mr_x', position: game.x}, ...game.detectives].filter(p => p.position != null) : [];
  if (game?.over && game.recap) {
    const f = game.recap.rounds[replay];
    people = [{id: 'mr_x', position: f.x}, ...f.detectives.map((position, i) => ({id: `detective_${i + 1}`, position}))];
  }
  for (const [id, g] of tokens) if (!people.some(p => p.id === id)) { g.remove(); tokens.delete(id); }
  for (const p of people) {
    let g = tokens.get(p.id);
    if (!g) {
      g = svg('g'); const lift = svg('g', {class: 'lift'});
      g.append(svg('circle', {class: 'turn', r: 27}), svg('ellipse', {class: 'shade', cx: 8, cy: 9, rx: 20, ry: 18}));
      lift.append(svg('path', {class: 'side', d: 'M-18 0V11A18 18 0 0 0 18 11V0Z'}), svg('circle', {class: 'cream', r: 18}), svg('circle', {class: 'top', r: 15}),
        svg('path', {class: 'glint', d: 'M-12-3A13 13 0 0 1 12-3'}), svg('text', {y: 6.6}, mark(p.id)));
      g.append(lift); tokens.set(p.id, g); $('tokens').append(g);
    }
    // Share the station when Mr. X is caught, so neither piece hides the other.
    const together = people.filter(q => q.position === p.position), n = layout.nodes[p.position];
    const x = n.x + (together.indexOf(p) - (together.length - 1) / 2) * 38, moved = g._at && g._at !== p.position;
    g.style.transform = `translate(${x}px, ${n.y}px)`;
    g.setAttribute('class', `token ${p.id}${!game.over && p.id === game.active ? ' active' : ''}${!game?.over && game?.switch.includes(p.id) ? ' switch' : ''}${moved ? ' travel' : g.classList.contains('travel') && g._at === p.position ? ' travel' : ''}`);
    if (moved) { const lift = g.lastChild; lift.getAnimations?.().forEach(a => { a.cancel(); a.play(); }); }
    g._at = p.position;
  }
}

// ------------------------------------------------------------- zoom and pan --
let view = {x: 0, y: 0, w: W}, viewFrame = 0, whole = true;
const aspect = () => { const r = $('stage').getBoundingClientRect(); return r.height ? r.width / r.height : W / H; };
const fullWidth = () => Math.max(W, H * aspect());
function clampView(v) {
  const w = Math.max(MIN_VIEW, Math.min(fullWidth(), v.w)), h = w / aspect();
  const hold = (p, size, limit) => size >= limit ? (limit - size) / 2 : Math.max(0, Math.min(limit - size, p));
  return {x: hold(v.x, w, W), y: hold(v.y, h, H), w};
}
function setView(v) {
  view = clampView(v);
  whole = view.w >= fullWidth() - 1;
  $('map').setAttribute('viewBox', `${view.x} ${view.y} ${view.w} ${view.w / aspect()}`);
  $('map').classList.toggle('zoomed', !whole);
  $('whole').hidden = whole;
  $('tooltip').hidden = true;
}
function glide(target, animate = true) {
  cancelAnimationFrame(viewFrame);
  const from = {...view}, to = clampView(target);
  if (!animate || calm()) { setView(to); return; }
  const began = performance.now();
  const step = now => {
    const t = Math.min(1, (now - began) / 280), k = 1 - (1 - t) ** 3;
    setView({x: from.x + (to.x - from.x) * k, y: from.y + (to.y - from.y) * k, w: from.w + (to.w - from.w) * k});
    if (t < 1) viewFrame = requestAnimationFrame(step);
  };
  viewFrame = requestAnimationFrame(step);
}
function fit(animate = true) { glide({x: 0, y: 0, w: fullWidth()}, animate); }
function centre(x, y, w, animate) { glide({x: x - w / 2, y: y - w / aspect() / 2, w}, animate); }
function zoomed(factor, at = [view.x + view.w / 2, view.y + view.w / aspect() / 2]) {
  const w = Math.max(MIN_VIEW, Math.min(fullWidth(), view.w * factor)), k = w / view.w;
  return {x: at[0] - (at[0] - view.x) * k, y: at[1] - (at[1] - view.y) * k, w};
}
function toMap(x, y) {
  const r = $('stage').getBoundingClientRect(), k = view.w / r.width;
  return [view.x + (x - r.left) * k, view.y + (y - r.top) * k];
}
/** Bring the player to move into view; on small screens, zoom in enough to tap. */
function frameTurn(animate = true) {
  if (!game?.human || game.over) return;
  const from = game.active === 'mr_x' ? game.x : game.detectives.find(d => d.id === game.active).position;
  if (!small()) {
    const n = layout.nodes[from], h = view.w / aspect(), edge = view.w * .1;
    const visible = n.x > view.x + edge && n.x < view.x + view.w - edge && n.y > view.y + edge && n.y < view.y + h - edge;
    if (!whole && !visible) centre(n.x, n.y, view.w, animate);
    return;
  }
  const points = [from, ...Object.keys(game.legal)].map(id => layout.nodes[id]);
  const xs = points.map(p => p.x), ys = points.map(p => p.y);
  const left = Math.min(...xs) - 45, right = Math.max(...xs) + 45, top = Math.min(...ys) - 60, bottom = Math.max(...ys) + 45;
  centre((left + right) / 2, (top + bottom) / 2, Math.max(right - left, (bottom - top) * aspect(), 360), animate);
}
function nearest(clientX, clientY, onlyLegal) {
  const [x, y] = toMap(clientX, clientY), reach = Math.max(16, 24 * view.w / $('stage').clientWidth);
  const legal = open();
  let best = null, distance = reach;
  for (const [id, n] of Object.entries(layout.nodes)) {
    if (onlyLegal && !legal[id] && !swapAt(id)) continue;
    const d = Math.hypot(n.x - x, n.y - y);
    if (d < distance) { best = id; distance = d; }
  }
  return best;
}
const pointers = new Map(); let gesture = null;
const map = $('map');
function beginGesture() {
  const ps = [...pointers.values()];
  gesture = {view: {...view}, moved: gesture?.moved || ps.length > 1, x: ps[0].x, y: ps[0].y,
    gap: ps.length > 1 ? Math.hypot(ps[0].x - ps[1].x, ps[0].y - ps[1].y) : 0};
}
map.addEventListener('pointerdown', e => {
  if (e.button) return;
  cancelAnimationFrame(viewFrame);
  map.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (pointers.size === 1) gesture = null;
  beginGesture();
});
map.addEventListener('pointermove', e => {
  if (!pointers.has(e.pointerId)) { if (e.pointerType === 'mouse') hover(e); return; }
  pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  const ps = [...pointers.values()], k = gesture.view.w / $('stage').clientWidth;
  if (ps.length > 1) {
    const gap = Math.hypot(ps[0].x - ps[1].x, ps[0].y - ps[1].y);
    const r = $('stage').getBoundingClientRect(), mx = (ps[0].x + ps[1].x) / 2 - r.left, my = (ps[0].y + ps[1].y) / 2 - r.top;
    const w = Math.max(MIN_VIEW, Math.min(fullWidth(), gesture.view.w * gesture.gap / Math.max(20, gap))), s = w / gesture.view.w;
    setView({x: gesture.view.x + mx * k * (1 - s), y: gesture.view.y + my * k * (1 - s), w});
  } else {
    const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
    if (!gesture.moved && Math.hypot(dx, dy) < 6) return;
    gesture.moved = true;
    if (!whole) { map.classList.add('panning'); setView({x: gesture.view.x - dx * k, y: gesture.view.y - dy * k, w: gesture.view.w}); }
  }
});
function endPointer(e, tapped) {
  if (!pointers.delete(e.pointerId)) return;
  if (pointers.size) { beginGesture(); return; }
  map.classList.remove('panning');
  if (tapped && !gesture.moved) { const id = nearest(e.clientX, e.clientY, true); if (id) tap(id); }
  gesture = null;
}
map.addEventListener('pointerup', e => endPointer(e, true));
map.addEventListener('pointercancel', e => endPointer(e, false));
map.addEventListener('pointerleave', () => { $('tooltip').hidden = true; });
function hover(e) {
  const id = layout && nearest(e.clientX, e.clientY, false), tip = $('tooltip');
  tip.hidden = !id;
  if (!id) return;
  const rides = open()[id], swap = swapAt(id), n = layout.nodes[id], r = $('stage').getBoundingClientRect();
  const odds = settings.suspects && !game?.over && game?.suspects.find(s => String(s[0]) === id)?.[1];
  tip.innerHTML = `<b>${id} ${esc(n.name)}</b><span>${(rides || n.nets).map(icon).join('')}${swap ? `Click to move ${esc(shortName(swap))}` : rides ? 'Click to choose' : esc(n.district)}${odds ? `, ${Math.max(1, Math.round(odds * 100))}% suspected` : ''}</span>`;
  tip.style.left = Math.min(e.clientX - r.left + 14, r.width - tip.offsetWidth - 8) + 'px';
  tip.style.top = Math.max(8, Math.min(e.clientY - r.top + 16, r.height - tip.offsetHeight - 8)) + 'px';
}
$('stage').addEventListener('wheel', e => {
  if (small() && !e.ctrlKey) return;    // Leave ordinary page scrolling alone.
  e.preventDefault();
  cancelAnimationFrame(viewFrame);
  const lines = e.deltaMode === 1 ? 16 : 1;
  setView(zoomed(Math.exp(Math.max(-60, Math.min(60, e.deltaY * lines)) * (e.ctrlKey ? .01 : .003)), toMap(e.clientX, e.clientY)));
}, {passive: false});
$('stage').addEventListener('keydown', e => {
  if (e.target !== $('stage') || e.metaKey || e.ctrlKey || e.altKey) return;
  const step = view.w * .15, pan = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]}[e.key];
  if (pan) glide({x: view.x + pan[0], y: view.y + pan[1], w: view.w}, false);
  else if (e.key === '+' || e.key === '=') glide(zoomed(.75));
  else if (e.key === '-') glide(zoomed(1 / .75));
  else if (e.key === '0') fit();
  else return;
  e.preventDefault();
});
new ResizeObserver(() => { cancelAnimationFrame(viewFrame); setView(whole ? {x: 0, y: 0, w: fullWidth()} : view); }).observe($('stage'));

// ------------------------------------------------------------------- events --
function learn() { closeAll(); guard(() => start({tutorial: true})); }
const actions = {
  start: () => guard(() => start()), again: () => start({restart: true}), restart: () => { closeAll(); guard(() => start({restart: true})); }, resume: sync, move: confirmMove, learn,
  switch() { side = side === 'HUMAN_MR_X' ? 'HUMAN_DETECTIVES' : 'HUMAN_MR_X'; start(); },
  menu() {
    closeAll(); run++; busy = false; stopReplay(); resumable = game && !game.over ? game.round : null;
    game = null; hidden.clear(); selected = ticket = coach = focusedReveal = null;
    $('notice').hidden = true; menu(); $('menu').querySelector('[data-action=start]').focus({preventScroll: true});
  },
  rules: showRules, settings: showSettings,
  hint, help: showHelp, options() { drawOptions(); show('options'); }, details() { drawDetails(); show('details'); },
  'zoom-in'() { closeAll(); glide(zoomed(.7)); }, 'zoom-out'() { closeAll(); glide(zoomed(1 / .7)); }, fit() { closeAll(); fit(); },
  'coach-done'() { coach = null; play(); },
  replay() {
    if (replayTimer) { stopReplay(); drawResult(); return; }
    if (replay >= game.recap.rounds.length - 1) showRound(0);
    replayTimer = setInterval(() => { showRound(replay + 1); if (replay >= game.recap.rounds.length - 1) { stopReplay(); drawResult(); } }, 800);
    drawResult();
  },
};
document.addEventListener('click', e => {
  // Pointer taps are handled above; this covers assistive-technology clicks.
  const station = e.target.closest?.('[data-node]');
  if (station) { if (e.detail === 0) tap(station.dataset.node); return; }
  const b = e.target.closest?.('button');
  if (!b || b.disabled) return;
  const d = b.dataset;
  if ('close' in d) b.closest('dialog').close();
  else if (d.side) { side = d.side; menu(); }
  else if (d.diff) { difficulty = d.diff; menu(); }
  else if (d.dest) {
    pick(d.dest, d.ticket);
    if (!e.detail) $('go').querySelector('.big')?.focus();   // From the keyboard, go on to confirm.
  }
  else if (d.swap) switchTo(d.swap);
  else if ('route' in d) toggleRoute(d.route);
  else if (d.setting) setSetting(d.setting, !settings[d.setting]);
  else if (d.reveal) {
    const entry = game?.reveals.find(v => v[0] === +d.reveal), n = entry && layout.nodes[entry[1]];
    if (!n) return;
    closeAll();
    if (game.over) { stopReplay(); showRound(entry[0]); } else { focusedReveal = focusedReveal === entry[0] ? null : entry[0]; play(); if (!focusedReveal) { fit(); return; } }
    if (small()) $('stage').scrollIntoView({block: 'start', behavior: calm() ? 'auto' : 'smooth'});
    centre(n.x, n.y, Math.min(560, fullWidth()));
  } else if (d.action) actions[d.action]?.();
});
document.addEventListener('input', e => { if (e.target.id === 'scrub') { stopReplay(); showRound(+e.target.value); } });
for (const type of ['pointerover', 'focusin']) document.addEventListener(type, e => {
  const id = e.target.closest?.('[data-dest]')?.dataset.dest;
  stations.forEach((g, key) => g.classList.toggle('preview', key === id));
});
document.addEventListener('keydown', e => {
  if (!game || e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]') || e.target.matches('input')) return;
  if (e.key === 'Escape') { cancel(); return; }
  if (game.over || e.target === $('stage') && e.key === '0') return;
  const key = lower(e.key);
  if (key === 'h') hint();
  else if (key === 'i') actions.details();
  else if (key === 'c') { setSetting('oneClick', !settings.oneClick); notice(settings.oneClick ? 'One-click travel is on.' : 'One-click travel is off.'); }
  else if ('123'.includes(key)) toggleRoute(TRANSPORTS[key - 1]);
  else if (key === '0' || key === 'a') toggleRoute();
  else if (key === 'b') setSetting('suspects', !settings.suspects);
});

// ------------------------------------------------------------------ loading --
function boardReady() { $('map-loading').hidden = true; }
$('board').addEventListener('load', boardReady);
$('board').addEventListener('error', () => { $('map-loading').textContent = 'The map did not load. Reload this page to try again.'; });
async function boot() {
  try {
    if (!texts) { texts = await request('/content.json'); loadSettings(); }
    if (!layout) { layout = await request('/layout.json'); buildMap(); setView({x: 0, y: 0, w: fullWidth()}); }
    // The image may already have finished before this script attached its listener.
    const probe = new Image(); probe.onload = boardReady; probe.src = '/board.svg';
    await sync();
  } catch (e) { notice(e.message, {action: boot, label: 'Try again', sticky: true, kind: 'failed'}); }
}
boot();
