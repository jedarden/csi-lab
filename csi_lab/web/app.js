// CSI Lab console. Traces describe radio-channel change; only the operator says who is there.
import { createActivity } from '/activity.js';

const POLL_MS = 1000;
const LOST_AFTER_MS = 4000;
const HISTORY_S = 1800;
const GUTTER = 64; // shared left margin keeps every track on one time axis

const TRACKS = [
  { key: 'variability', title: 'Channel activity — within-window variation (log amplitude)', height: 56, unit: 3 },
  { key: 'shift', title: 'Channel change — shift from previous window (log amplitude)', height: 56, unit: 3 },
  { key: 'level', title: 'Signal level — median log amplitude', height: 48, unit: 2, floating: true },
  { key: 'fps', title: 'Frames per second', height: 40, unit: 1 },
  { key: 'profile', title: 'Signal by subcarrier index — darker blue is weaker (log amplitude)', height: 72 },
];

// One timeline row per state: position, not color, says which state a bar is.
const STATE_ROWS = [['seated', 'Seated'], ['standing', 'Standing'], ['still', 'Still'], ['moving', 'Moving'],
  ['unspecified', 'Person'], ['empty', 'Empty'], ['unknown', 'Unknown']];
const ROW_HEIGHT = 14;
const STRIP_HEIGHT = 36;
const METRICS = {
  variability: { name: 'activity', floor: 0.1, unit: 3 },
  shift: { name: 'change', floor: 0.1, unit: 3 },
  level: { name: 'signal level', floor: 0.2, unit: 2, floating: true },
};

const STATUS = {
  idle: '○ Not started', starting: '… Starting', streaming: '● Streaming', stale: '▲ STALE — no recent frames',
  stopping: '… Stopping', stopped: '■ Stopped', finished: '■ Finished', failed: '✕ Failed',
};

let state = null;
let bootId = null;
let since = 0;
let lastOk = 0;
let clockOffset = 0;
let range = 300;
let hoverTime = null;
let editing = null;
let drag = null;
const points = new Map();
const cards = new Map();
const rooms = new Map();

const $ = (selector, root = document) => root.querySelector(selector);
const now = () => Date.now() / 1000 + clockOffset;
const connected = () => lastOk && Date.now() - lastOk < LOST_AFTER_MS;

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

const clockTime = (value) => new Date(value).toLocaleTimeString([], { hour12: false });
const STILL_TRUE_AFTER_S = 1800;

function dayTime(value) {
  const date = new Date(value);
  const today = date.toDateString() === new Date().toDateString();
  return today ? clockTime(value) : `${date.toLocaleDateString()} ${clockTime(value)}`;
}

function duration(seconds) {
  seconds = Math.max(0, Math.round(seconds));
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
  return h ? `${h}h ${m}m` : m ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`;
}

function reportText(label) {
  if (label.presence === 'empty') return 'room empty (confirmed)';
  if (label.presence === 'unknown') return 'unknown';
  return `person present · ${label.posture === 'unspecified' ? 'posture not given' : label.posture}`;
}

function shortReport(label) {
  if (label.presence === 'empty') return 'EMPTY';
  if (label.presence === 'unknown') return 'UNKNOWN';
  return label.posture === 'unspecified' ? 'PERSON' : `PERSON ${label.posture}`;
}

const stateKey = (label) => (label.presence === 'person_present' ? label.posture : label.presence);
const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-');
const seconds = (iso) => Date.parse(iso) / 1000;

// Labels made by one report share a group; show and count each report once.
function reports(labels) {
  const seen = new Set();
  return labels.filter((l) => {
    const key = l.group_id ?? l.label_id;
    return seen.has(key) ? false : seen.add(key);
  });
}

const roomReports = (view) => reports(state.labels.filter((l) => l.status === 'active' && view.ids.includes(l.node)));
const labelAt = (labels, time) => labels.find((l) => seconds(l.start_at) <= time && (!l.end_at || seconds(l.end_at) >= time));

const percent = (value) => (value == null ? '—' : `${(value * 100).toFixed(value && value < 0.1 ? 1 : 0)}%`);
const number = (value, digits = 1) => (value == null ? '—' : value.toFixed(digits));

// Requests ----------------------------------------------------------------

function showMessage(text) {
  const box = $('#message');
  box.textContent = text;
  box.hidden = !text;
  clearTimeout(showMessage.timer);
  if (text) showMessage.timer = setTimeout(() => { box.hidden = true; }, 8000);
}

async function request(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(path, {
      method: 'POST', signal: controller.signal,
      headers: { 'Content-Type': 'application/json', 'X-CSI-Console': '1' },
      body: JSON.stringify(body),
    });
    const value = await response.json();
    if (!response.ok) {
      const refusal = new Error(value.error || `request failed (${response.status})`);
      refusal.refused = true; // The server answered: nothing was recorded.
      throw refusal;
    }
    return value.result;
  } finally {
    clearTimeout(timer);
  }
}

async function act(path, body) {
  if (!connected()) {
    showMessage('Not recorded: the console is disconnected.');
    return false;
  }
  try {
    await request(path, body);
    showMessage('');
    await poll();
    return true;
  } catch (error) {
    showMessage(error.refused ? `Not recorded: ${error.message}`
      : `No answer from the console (${error.message}). Check the reports table before trying again.`);
    return false;
  }
}

let polling = null;

function poll() {
  polling ??= fetchState().finally(() => { polling = null; });
  return polling;
}

async function fetchState() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), LOST_AFTER_MS);
  try {
    const response = await fetch(`/api/state?since=${since}`, { signal: controller.signal });
    if (!response.ok) throw new Error(`status ${response.status}`);
    const value = await response.json();
    if (bootId !== null && value.boot_id !== bootId) {
      // A restarted console may have other nodes; no old card may survive it.
      window.location.reload();
      return;
    }
    bootId = value.boot_id;
    state = value;
    lastOk = Date.now();
    clockOffset = value.server_time - Date.now() / 1000;
    for (const node of value.nodes) {
      const history = points.get(node.id) ?? [];
      history.push(...node.points);
      points.set(node.id, history.filter((p) => value.server_time - p.t <= HISTORY_S));
    }
    since = value.cursor;
    render();
  } catch {
    // Shown by the watchdog below; old values must not look current.
  } finally {
    clearTimeout(timer);
  }
}

function connectionWatch() {
  const ok = connected();
  document.body.classList.toggle('disconnected', !ok);
  $('#disconnected').hidden = ok;
  setText($('#connection'), ok
    ? `Connected · console time ${clockTime(now() * 1000)} · ${state.free_gb} GB free`
    : lastOk ? `Disconnected · last update ${clockTime(lastOk)}` : 'Connecting…');
  for (const button of document.querySelectorAll('button.action')) {
    button.disabled = !ok || button.dataset.off === '1';
  }
}

// Rooms: one place to see and set what was true ----------------------------

function buildRoom(name, nodes) {
  const view = { name, ids: nodes.map((n) => n.id), strips: new Map() };
  const note = el('input', { class: 'note', maxlength: '500', placeholder: 'Optional note (where, facing what…)', 'aria-label': `Note for ${name}` });
  const report = async (presence, posture, extra = {}) => {
    const done = await act('/api/labels/start', { node: view.ids[0], presence, posture, note: note.value, client_time: new Date().toISOString(), ...extra });
    if (done) note.value = '';
    return done;
  };
  view.current = el('span', { class: 'current' });
  view.choices = {};
  const choice = (key, text, onclick) => {
    view.choices[key] = el('button', { type: 'button', class: 'action report', 'aria-pressed': 'false', 'data-report': key, onclick }, text);
    return view.choices[key];
  };
  const emptyCheck = el('input', { type: 'checkbox' });
  const emptyStart = el('button', { type: 'button', class: 'action', 'data-off': '1', onclick: async () => {
    if (await report('empty', null, { confirmed_empty: emptyCheck.checked })) closeEmpty();
  } }, 'Start “room empty”');
  const emptyBox = el('div', { class: 'confirm-empty' },
    el('label', {}, emptyCheck, ' I checked: no person or pet is in this room now'),
    emptyStart, el('button', { type: 'button', onclick: () => closeEmpty() }, 'Cancel'));
  emptyBox.hidden = true;
  const closeEmpty = () => { emptyBox.hidden = true; emptyCheck.checked = false; allow(emptyStart, false); };
  emptyCheck.addEventListener('change', () => allow(emptyStart, emptyCheck.checked));
  view.end = el('button', { type: 'button', class: 'action end', onclick: async () => {
    for (const open of view.open) await act('/api/labels/end', { label_id: open.label_id });
  } }, 'End label');
  const mark = el('button', { type: 'button', class: 'action mark', onclick: () => openAdd(view, now() - 60, now()) }, 'Mark past time…');

  const lane = (canvas, isStates) => {
    canvas.addEventListener('pointerdown', (event) => beginDrag(event, view, isStates));
    canvas.addEventListener('pointermove', (event) => (drag ? moveDrag(event) : hoverRoom(event, view)));
    canvas.addEventListener('pointerup', finishDrag);
    canvas.addEventListener('pointercancel', () => { drag = null; drawAll(); });
    canvas.addEventListener('pointerleave', () => { hoverTime = null; $('#tooltip').hidden = true; drawAll(); });
    return canvas;
  };
  view.states = lane(el('canvas', { class: 'states', role: 'img', 'aria-label': `${name}: reported states` }), true);
  const lanes = [view.states];
  for (const id of view.ids) {
    const canvas = lane(el('canvas', { class: 'strip', role: 'img', 'aria-label': `${name}: signal from ${id}` }), false);
    canvas.style.height = `${STRIP_HEIGHT}px`;
    const title = el('span');
    const output = el('output');
    view.strips.set(id, { canvas, title, output });
    lanes.push(el('div', { class: 'track-title' }, title, output), canvas);
  }

  view.element = el('section', { class: 'room-lanes', id: `room-${slug(name)}`, 'aria-label': name },
    el('div', { class: 'room-head' }, el('h3', {}, name), view.current),
    el('div', { class: 'buttons' },
      choice('seated', 'Seated', () => report('person_present', 'seated')),
      choice('standing', 'Standing', () => report('person_present', 'standing')),
      choice('still', 'Still', () => report('person_present', 'still')),
      choice('moving', 'Moving', () => report('person_present', 'moving')),
      choice('empty', 'Room empty…', () => { emptyBox.hidden = false; }),
      choice('unknown', 'Unknown', () => report('unknown', null)),
      view.end, mark, note),
    emptyBox, ...lanes);
  $('#rooms').append(view.element);
  return view;
}

function renderRooms() {
  const grouped = new Map();
  for (const node of state.nodes) {
    if (node.replay) continue;
    const name = node.room || node.id;
    grouped.set(name, [...(grouped.get(name) ?? []), node]);
  }
  for (const [name, nodes] of grouped) {
    const view = rooms.get(name) ?? rooms.set(name, buildRoom(name, nodes)).get(name);
    const open = reports(state.labels.filter((l) => l.status === 'active' && !l.end_at && view.ids.includes(l.node)));
    view.open = open;
    const running = nodes.some((n) => ['starting', 'streaming', 'stale', 'stopping'].includes(n.status));
    const age = open.length ? now() - seconds(open[0].start_at) : 0;
    setText(view.current, open.length > 1 ? 'The boards here have different open reports. Press End label.'
      : open.length
        ? `You report: ${reportText(open[0])} — since ${dayTime(open[0].start_at)} (${duration(age)})${age > STILL_TRUE_AFTER_S ? ' — still true? End or correct it if not' : ''}${open[0].note ? ` · “${open[0].note}”` : ''}${running ? '' : ' · no capture running, so no CSI matches this'}`
        : 'No report: this time is unlabeled (not “empty”).');
    for (const [key, button] of Object.entries(view.choices)) {
      button.setAttribute('aria-pressed', String(open.length === 1 && stateKey(open[0]) === key));
      allow(button, true);
    }
    allow(view.end, open.length > 0);
    allow(view.element.querySelector('button.mark'), true);
  }
}

// Node cards --------------------------------------------------------------

function allow(button, on) {
  button.dataset.off = on ? '' : '1';
  button.disabled = !on || !connected();
}

function buildCard(node) {
  const card = { id: node.id, canvases: {}, outputs: {}, tiles: {} };
  const start = el('button', { type: 'button', class: 'action start', onclick: () => act('/api/capture/start', { node: node.id }) }, 'Start capture');
  const stop = el('button', { type: 'button', class: 'action stop', onclick: () => act('/api/capture/stop', { node: node.id }) }, 'Stop capture');
  card.status = el('span', { class: 'status', role: 'status' });
  card.detail = el('span', { class: 'room' });
  card.error = el('p', { class: 'node-error' });

  const tiles = el('dl', { class: 'tiles' });
  for (const [key, title] of [['fps', 'Frames / s'], ['age', 'Last frame'], ['rejects', 'Parse rejects'],
    ['drops', 'Queue drops'], ['groups', 'Source/PHY groups'], ['rssi', 'RSSI dBm'], ['health', 'Watchdog / boots']]) {
    card.tiles[key] = el('dd', { 'data-tile': key }, '—');
    tiles.append(el('div', { class: 'tile' }, el('dt', {}, title), card.tiles[key]));
  }

  const tracks = el('div', { class: 'tracks' });
  for (const track of TRACKS) {
    const canvas = el('canvas', { height: track.height, 'aria-label': `${node.id}: ${track.title}`, role: 'img' });
    canvas.style.height = `${track.height}px`;
    canvas.addEventListener('pointermove', (event) => hover(event, node.id));
    canvas.addEventListener('pointerleave', () => { hoverTime = null; $('#tooltip').hidden = true; drawAll(); });
    card.canvases[track.key] = canvas;
    card.outputs[track.key] = el('output');
    tracks.append(el('div', { class: 'track' },
      el('div', { class: 'track-title' }, el('span', {}, track.title), card.outputs[track.key]), canvas));
  }
  card.axis = el('canvas', { height: 16 });
  card.axis.style.height = '16px';
  tracks.append(card.axis);

  card.rows = el('tbody');
  card.table = el('details', {}, el('summary', {}, 'Recent windows as a table'),
    el('div', { class: 'scroll' }, el('table', {},
      el('thead', {}, el('tr', {}, ...['Time', 'Frames/s', 'Variation', 'Change', 'Level', 'Groups', 'Unavailable because'].map((t) => el('th', {}, t)))),
      card.rows)));

  card.element = el('article', { class: 'card', id: `node-${node.id}` },
    el('div', { class: 'card-head' },
      el('h3', {}, node.id, ' ', card.detail),
      el('div', {}, card.status, ' ', start, ' ', stop)),
    card.error, tiles,
    node.replay ? el('p', { class: 'algorithm-note' }, 'Replay of a stored capture: it has no row on the timeline and cannot be labelled.') : null,
    el('p', { class: 'algorithm-note' }, 'Person presence: UNKNOWN — no calibrated model. Blue traces show radio-channel change only.'),
    card.signal = el('details', { class: 'signal', ontoggle: () => drawAll() }, el('summary', {}, 'Signal details'), tracks, card.table));
  card.start = start;
  card.stop = stop;
  $('#nodes').append(card.element);
  return card;
}

function renderCard(node) {
  const card = cards.get(node.id) ?? cards.set(node.id, buildCard(node)).get(node.id);
  const detail = [node.room || 'room not named', node.host ? `via ${node.host}` : node.transport];
  if (node.recorded_at) detail.push(`recorded ${new Date(node.recorded_at).toLocaleString()}`);
  if (card.detail.dataset.text !== detail.join() + node.synthetic + node.replay) {
    card.detail.dataset.text = detail.join() + node.synthetic + node.replay;
    card.detail.replaceChildren(`— ${detail.join(' · ')}`,
      ...(node.synthetic ? [el('span', { class: 'badge' }, 'SYNTHETIC')] : []),
      ...(node.replay ? [el('span', { class: 'badge' }, 'REPLAY')] : []));
  }
  const q = node.quality;
  card.status.dataset.state = node.status;
  setText(card.status, STATUS[node.status] ?? node.status);
  const running = ['starting', 'streaming', 'stale', 'stopping'].includes(node.status);
  allow(card.start, !running);
  allow(card.stop, running && node.status !== 'stopping');
  setText(card.error, node.error ? `Last capture problem: ${node.error}` : '');
  card.error.hidden = !node.error;

  const live = node.status === 'streaming';
  setText(card.tiles.fps, live ? number(q.fps) : '—');
  setText(card.tiles.age, q.last_frame_age_s == null ? 'never' : `${duration(q.last_frame_age_s)} ago`);
  setText(card.tiles.rejects, q.lines ? `${q.malformed + q.rejected_frames} of ${q.lines} lines` : '—');
  card.tiles.rejects.title = Object.entries(q.parse_errors).map(([k, v]) => `${k}: ${v}`).join('\n');
  setText(card.tiles.drops, q.queue_drop_fraction == null ? 'not reported yet'
    : `${percent(q.queue_drop_fraction)} (latest ${percent(q.queue_drop_fraction_latest)})`);
  setText(card.tiles.groups, q.groups == null ? '—' : `${q.groups}${q.group_share == null ? '' : ` · top ${percent(q.group_share)}`}`);
  setText(card.tiles.rssi, number(q.rssi, 0));
  setText(card.tiles.health, `${q.watchdog_events} / ${q.boot_markers}${q.output_errors ? ` · ${q.output_errors} output errors` : ''}`);
  card.element.querySelector('.tiles').classList.toggle('gray', !live);

  if (card.table.open) {
    const history = (points.get(node.id) ?? []).slice(-30).reverse();
    card.rows.replaceChildren(...history.map((p) => el('tr', {}, ...[clockTime(p.t * 1000), number(p.fps), number(p.variability, 3),
      number(p.shift, 3), number(p.level, 2), String(p.groups), p.reason ? p.reason.replaceAll('_', ' ') : ''].map((v) => el('td', {}, v)))));
  }
}

// Charts ------------------------------------------------------------------

function prepare(canvas) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth, height = parseInt(canvas.style.height, 10);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  const context = canvas.getContext('2d');
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  context.font = '10px system-ui, sans-serif';
  return { context, width, height };
}

const RAMP = [[14, 61, 126], [37, 125, 224], [132, 185, 243], [204, 227, 253]];

function rampColor(value) {
  const position = (value / 255) * (RAMP.length - 1);
  const low = Math.min(RAMP.length - 2, Math.floor(position)), mix = position - low;
  return `rgb(${RAMP[low].map((c, i) => Math.round(c + (RAMP[low + 1][i] - c) * mix)).join(',')})`;
}

const theme = () => {
  const style = getComputedStyle(document.documentElement);
  return (name) => style.getPropertyValue(name).trim();
};

const axisX = (start) => (time, width) => GUTTER + ((time - start) / range) * (width - GUTTER);

function baseline(context, color, width, height) {
  context.strokeStyle = color('--grid');
  context.lineWidth = 1;
  context.beginPath();
  context.moveTo(GUTTER, height - 0.5);
  context.lineTo(width, height - 0.5);
  context.stroke();
}

const clipPlot = (context, width, height) => { context.beginPath(); context.rect(GUTTER, 0, width - GUTTER, height); context.clip(); };

function crosshair(context, color, x, width, height, start) {
  if (hoverTime == null || hoverTime < start || drag) return;
  context.strokeStyle = color('--muted');
  context.lineWidth = 1;
  context.beginPath();
  context.moveTo(x(hoverTime, width), 0);
  context.lineTo(x(hoverTime, width), height);
  context.stroke();
}

function drawSeries(context, color, history, key, spec, x, width, height) {
  const values = history.map((p) => p[key]).filter((v) => v != null);
  if (!values.length) return;
  let top = Math.max(...values), bottom = spec.floating ? Math.min(...values) : 0;
  if (top - bottom < spec.floor) top = bottom + spec.floor;
  context.fillStyle = color('--muted');
  const digits = spec.unit === 1 ? 0 : spec.unit === 2 ? 1 : 2;
  context.fillText(top.toFixed(digits), 2, 9);
  context.fillText(bottom.toFixed(digits), 2, height - 2);
  const y = (value) => height - 3 - ((value - bottom) / (top - bottom)) * (height - 8);
  context.save();
  clipPlot(context, width, height);
  context.strokeStyle = color('--algorithm');
  context.fillStyle = color('--algorithm');
  context.lineWidth = 2;
  context.lineJoin = context.lineCap = 'round';
  const bucket = state.bucket_seconds;
  let previous = null;
  for (const point of history) {
    const value = point[key];
    if (value == null) { previous = null; continue; }
    const at = [x(point.t + bucket / 2, width), y(value)];
    // Never draw across a missing window.
    if (previous && point.t - previous.t <= bucket * 1.5) {
      context.beginPath();
      context.moveTo(...previous.at);
      context.lineTo(...at);
      context.stroke();
    } else {
      context.fillRect(at[0] - 1.5, at[1] - 1.5, 3, 3);
    }
    previous = { t: point.t, at };
  }
  context.restore();
}

function latestText(history, key, unit, end) {
  const latest = [...history].reverse().find((p) => p[key] != null && end - p.t < 3 * state.bucket_seconds);
  return latest ? number(latest[key], unit === 1 ? 1 : unit === 2 ? 2 : 3) : 'no current value';
}

const visibleHistory = (id, start) => (points.get(id) ?? []).filter((p) => p.t + state.bucket_seconds >= start);

function stateRows(labels) {
  const unspecified = labels.some((l) => stateKey(l) === 'unspecified');
  return STATE_ROWS.filter(([key]) => key !== 'unspecified' || unspecified);
}

function drawSelection(context, color, view, x, width, height) {
  if (drag?.view !== view || !drag.moved) return;
  const from = x(Math.min(drag.from, drag.to), width), to = x(Math.max(drag.from, drag.to), width);
  context.save();
  context.globalAlpha = 0.25;
  context.fillStyle = color('--ink');
  context.fillRect(from, 0, to - from, height);
  context.restore();
}

function drawRoom(view) {
  const color = theme();
  const end = drag?.end ?? now(), start = end - range;
  const labels = roomReports(view);
  const x = axisX(start);
  const span = (label, width) => [x(seconds(label.start_at), width), x(label.end_at ? seconds(label.end_at) : end, width)];

  const rows = stateRows(labels);
  view.rows = rows;
  view.states.style.height = `${rows.length * ROW_HEIGHT}px`;
  {
    const { context, width, height } = prepare(view.states);
    rows.forEach(([, title], index) => {
      context.fillStyle = color('--muted');
      context.fillText(title, 2, index * ROW_HEIGHT + 11);
      context.strokeStyle = color('--grid');
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(GUTTER, (index + 1) * ROW_HEIGHT - 0.5);
      context.lineTo(width, (index + 1) * ROW_HEIGHT - 0.5);
      context.stroke();
    });
    context.save();
    clipPlot(context, width, height);
    context.fillStyle = context.strokeStyle = color('--operator');
    context.lineWidth = 2;
    for (const label of labels) {
      const [from, to] = span(label, width);
      const row = rows.findIndex(([key]) => key === stateKey(label));
      if (to < GUTTER || row < 0) continue;
      const left = Math.max(GUTTER, from), size = Math.max(3, to - left - 1), top = row * ROW_HEIGHT + 2;
      if (label.presence === 'person_present') context.fillRect(left, top, size, ROW_HEIGHT - 4);
      else {
        context.setLineDash(label.presence === 'unknown' ? [4, 3] : []);
        context.strokeRect(left + 1, top + 1, Math.max(1, size - 2), ROW_HEIGHT - 6);
        context.setLineDash([]);
      }
    }
    context.restore();
    drawSelection(context, color, view, x, width, height);
    crosshair(context, color, x, width, height, start);
  }

  const key = $('#metric').value, spec = METRICS[key];
  for (const [id, strip] of view.strips) {
    const { context, width, height } = prepare(strip.canvas);
    const history = visibleHistory(id, start);
    // Tint the signal with what was reported then, so the two can be compared.
    context.save();
    clipPlot(context, width, height);
    for (const label of labels) {
      if (label.presence === 'unknown') continue;
      const [from, to] = span(label, width);
      context.globalAlpha = 0.14;
      context.fillStyle = color(label.presence === 'empty' ? '--muted' : '--operator');
      context.fillRect(from, 0, to - from, height);
      context.globalAlpha = 0.6;
      context.fillRect(from, 0, 1, height);
      context.fillRect(to - 1, 0, 1, height);
    }
    context.restore();
    baseline(context, color, width, height);
    drawSeries(context, color, history, key, spec, x, width, height);
    drawSelection(context, color, view, x, width, height);
    crosshair(context, color, x, width, height, start);
    setText(strip.title, `${id} — ${spec.name}`);
    setText(strip.output, latestText(history, key, spec.unit, end));
  }
}

function drawAxis(canvas) {
  const color = theme();
  const end = drag?.end ?? now(), start = end - range;
  const { context, width } = prepare(canvas);
  context.fillStyle = color('--muted');
  const step = range <= 120 ? 30 : range <= 300 ? 60 : range <= 600 ? 120 : 300;
  for (let tick = Math.ceil(start / step) * step; tick <= end; tick += step) {
    const at = axisX(start)(tick, width);
    if (at < width - 30) context.fillText(clockTime(tick * 1000).slice(0, 5), Math.max(GUTTER, at - 12), 11);
  }
}

function drawCard(card) {
  if (!card.signal.open) return;
  const color = theme();
  const end = now(), start = end - range, bucket = state.bucket_seconds;
  const history = visibleHistory(card.id, start);
  const x = axisX(start);

  for (const track of TRACKS) {
    const { context, width, height } = prepare(card.canvases[track.key]);
    baseline(context, color, width, height);
    if (track.key === 'profile') {
      context.save();
      clipPlot(context, width, height);
      for (const point of history) {
        if (!point.profile) continue;
        const left = x(point.t, width), size = Math.max(1, x(point.t + bucket, width) - left);
        const row = height / point.profile.length;
        point.profile.forEach((value, index) => {
          if (value == null) return;
          context.fillStyle = rampColor(value);
          context.fillRect(left, index * row, size, row + 0.5);
        });
      }
      context.restore();
    } else {
      const floor = { variability: 0.1, shift: 0.1, level: 0.2, fps: 5 }[track.key];
      drawSeries(context, color, history, track.key, { floor, unit: track.unit, floating: track.floating }, x, width, height);
    }
    crosshair(context, color, x, width, height, start);
    setText(card.outputs[track.key], track.key === 'profile' ? '' : latestText(history, track.key, track.unit, end));
  }
  drawAxis(card.axis);
}

function drawAll() {
  if (!state) return;
  for (const view of rooms.values()) drawRoom(view);
  drawAxis($('#axis'));
  for (const card of cards.values()) drawCard(card);
}

// Pointer: hover to read, drag to mark a stretch, click a bar to correct it.

function timeAt(event, end) {
  const box = event.currentTarget.getBoundingClientRect();
  const fraction = (event.clientX - box.left - GUTTER) / (box.width - GUTTER);
  return { fraction, time: end - range + Math.min(1, Math.max(0, fraction)) * range };
}

function beginDrag(event, view, isStates) {
  if (!state || !connected() || event.button !== 0) return;
  const end = now();
  const { fraction, time } = timeAt(event, end);
  if (fraction < 0) return;
  const box = event.currentTarget.getBoundingClientRect();
  const row = isStates ? view.rows?.[Math.floor((event.clientY - box.top) / ROW_HEIGHT)]?.[0] : null;
  event.currentTarget.setPointerCapture(event.pointerId);
  drag = { view, end, from: time, to: time, x: event.clientX, row, moved: false };
  $('#tooltip').hidden = true;
}

function moveDrag(event) {
  drag.to = timeAt(event, drag.end).time;
  drag.moved ||= Math.abs(event.clientX - drag.x) >= 6;
  drawAll();
}

function finishDrag() {
  if (!drag) return;
  const { view, from, to, row, moved } = drag;
  drag = null;
  drawAll();
  if (moved) {
    openAdd(view, Math.min(from, to), Math.min(Math.max(from, to), now()), row);
    return;
  }
  const at = roomReports(view).filter((l) => !row || stateKey(l) === row);
  const label = labelAt(at, from);
  if (label) openCorrection(label.label_id);
}

function showTip(event, lines) {
  const tip = $('#tooltip');
  tip.textContent = lines.join('\n');
  tip.hidden = false;
  tip.style.left = `${Math.max(8, Math.min(event.clientX + 14, window.innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${Math.min(event.clientY + 14, window.innerHeight - tip.offsetHeight - 8)}px`;
}

const windowAt = (id, time) => (points.get(id) ?? []).find((p) => time >= p.t && time < p.t + state.bucket_seconds);

function hoverRoom(event, view) {
  if (!state) return;
  const { fraction, time } = timeAt(event, now());
  if (fraction < 0 || fraction > 1) return;
  hoverTime = time;
  const label = labelAt(roomReports(view), time);
  showTip(event, [`${view.name} · ${clockTime(time * 1000)}`, `Your report: ${label ? reportText(label) : 'unlabeled'}`,
    ...view.ids.map((id) => {
      const point = windowAt(id, time);
      return point ? `${id}: activity ${number(point.variability, 3)} · change ${number(point.shift, 3)} · ${number(point.fps)} f/s`
        : `${id}: no CSI here`;
    })]);
  drawAll();
}

function hover(event, id) {
  if (!state) return;
  const { fraction, time } = timeAt(event, now());
  if (fraction < 0 || fraction > 1) return;
  hoverTime = time;
  const point = windowAt(id, time);
  const label = labelAt(state.labels.filter((l) => l.node === id && l.status === 'active'), time);
  const lines = [`${id} · ${clockTime(time * 1000)}`, `Your report: ${label ? reportText(label) : 'unlabeled'}`];
  lines.push(point ? `Variation ${number(point.variability, 3)}\nChange ${number(point.shift, 3)}\nLevel ${number(point.level, 2)}\nFrames/s ${number(point.fps)}`
    : 'No CSI window here');
  if (point?.reason) lines.push(point.reason.replaceAll('_', ' '));
  showTip(event, lines);
  drawAll();
}

// Reports, drafts, export -------------------------------------------------

let draftsShown = '';

function renderDrafts() {
  const pending = state.drafts.filter((d) => d.status === 'pending');
  const box = $('#drafts');
  box.hidden = !pending.length;
  const signature = pending.map((d) => d.draft_id).join();
  if (signature === draftsShown) return;
  draftsShown = signature;
  box.replaceChildren(el('h2', {}, 'Waiting for your confirmation'), ...pending.map((draft) => {
    const known = state.nodes.some((n) => n.id === draft.node && !n.replay);
    return el('div', {},
      el('blockquote', {}, `“${draft.statement}”`),
      el('p', {}, `Your earlier statement about ${draft.node}: ${reportText(draft)}. Recorded ${new Date(draft.recorded_at).toLocaleString()}; the time it was observed is unknown. It is not a label. Confirming starts a label from now — nothing earlier is filled in.`),
      el('button', { type: 'button', class: 'action confirm-draft', 'data-off': known ? '' : '1', onclick: () => act('/api/drafts/confirm', { draft_id: draft.draft_id, still_true: true, client_time: new Date().toISOString() }) }, 'It is still true — start the label now'),
      ' ',
      el('button', { type: 'button', class: 'action dismiss-draft', onclick: () => act('/api/drafts/dismiss', { draft_id: draft.draft_id }) }, 'Dismiss'));
  }));
}

let tableShown = '';

function renderLabels() {
  allow($('#undo'), Boolean(state.undo));
  setText($('#undo'), state.undo ? `Undo last change (${state.undo.action.replace('_', ' ')} · ${state.undo.nodes.join(', ')})` : 'Undo last change');
  const body = $('#labels tbody');
  const rows = reports([...state.labels].reverse()).slice(0, 100);
  const signature = rows.map((l) => `${l.label_id}:${l.revision}`).join();
  if (signature !== tableShown) {
    tableShown = signature;
    body.replaceChildren(...rows.map((label) => {
      const active = label.status === 'active';
      const how = [{ operator_live: 'live click', operator_retrospective: 'marked afterwards' }[label.provenance.kind] ?? 'confirmed statement'];
      if (label.provenance.times_corrected) how.push('times corrected');
      if (label.synthetic) how.push('SYNTHETIC node');
      if (label.status === 'void') how.push('voided');
      return el('tr', { class: label.status, 'data-label': label.label_id },
        el('td', {}, label.room || label.node), el('td', {}, reportText(label)), el('td', {}, dayTime(label.start_at)),
        el('td', {}, label.end_at ? dayTime(label.end_at) : active ? 'ongoing' : '—'), el('td', { class: 'length' }),
        el('td', {}, how.join(', ')), el('td', { class: 'note' }, label.note),
        el('td', {}, ...(active ? [
          el('button', { type: 'button', class: 'action correct', onclick: () => openCorrection(label.label_id) }, 'Correct'), ' ',
          el('button', { type: 'button', class: 'action void', onclick: () => {
            const reason = window.prompt('Why is this report wrong? (kept in the history)');
            if (reason?.trim()) act('/api/labels/void', { label_id: label.label_id, reason });
          } }, 'Void')] : [])));
    }));
  }
  rows.forEach((label, index) => {
    const end = label.end_at ? Date.parse(label.end_at) / 1000 : now();
    const voidedOpen = label.status !== 'active' && !label.end_at;
    setText(body.rows[index].cells[4], voidedOpen ? '—' : duration(end - Date.parse(label.start_at) / 1000));
  });
}

function renderSessions() {
  setText($('#session'), state.session_id ? `Recording session ${state.session_id}` : 'No recording session yet');
  const select = $('#export-session');
  if (select.dataset.list !== state.sessions.join()) {
    const chosen = select.value;
    select.dataset.list = state.sessions.join();
    select.replaceChildren(...state.sessions.map((id) => el('option', { value: id }, id)));
    if (state.sessions.includes(chosen)) select.value = chosen;
  }
  allow($('#export'), state.sessions.length > 0);
}

// Correction --------------------------------------------------------------

function localInput(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
}

function showDialog(title, adding) {
  const form = $('#correct form');
  setText($('#correct h2'), title);
  form.reason.closest('label').hidden = adding;
  form.reason.required = !adding;
  form.end_at.required = adding;
  $('#correct-void').hidden = adding;
  setText($('#correct-save'), adding ? 'Save report' : 'Save correction');
  syncCorrectionFields();
  setText($('#correct-error'), '');
  $('#correct').showModal();
}

function openAdd(view, from, to, row) {
  const form = $('#correct form');
  form.reset();
  form.presence.value = !row ? '' : ['empty', 'unknown'].includes(row) ? row : 'person_present';
  form.posture.value = row && !['empty', 'unknown'].includes(row) ? row : 'unspecified';
  const start = new Date(from * 1000).toISOString(), end = new Date(to * 1000).toISOString();
  form.start_at.value = localInput(start);
  form.end_at.value = localInput(end);
  editing = { view, start: form.start_at.value, end: form.end_at.value, exact: { start, end } };
  showDialog(`Mark ${view.name}: what was true then?`, true);
}

function openCorrection(id) {
  const label = state.labels.find((l) => l.label_id === id);
  if (!label) return;
  const form = $('#correct form');
  form.reset();
  form.presence.value = label.presence;
  form.posture.value = label.posture ?? 'unspecified';
  form.confirmed_empty.checked = label.confirmed_empty;
  form.start_at.value = localInput(label.start_at);
  form.end_at.value = localInput(label.end_at);
  form.note.value = label.note;
  editing = { label, start: form.start_at.value, end: form.end_at.value };
  showDialog(`Correct a report: ${label.room || label.node}`, false);
}

function syncCorrectionFields() {
  const form = $('#correct form');
  form.posture.closest('label').hidden = form.presence.value !== 'person_present';
  form.confirmed_empty.closest('label').hidden = form.presence.value !== 'empty';
  form.confirmed_empty.required = form.presence.value === 'empty';
}

async function saveCorrection(event) {
  event.preventDefault();
  const form = event.target;
  const presence = form.presence.value;
  const changes = { presence, note: form.note.value };
  if (presence === 'person_present') changes.posture = form.posture.value;
  if (presence === 'empty') changes.confirmed_empty = form.confirmed_empty.checked;
  const typed = (field) => new Date(form[`${field}_at`].value).toISOString();
  try {
    if (!connected()) throw new Error('the console is disconnected');
    if (editing.view) {
      // Unedited times keep the precision of the drag.
      const time = (field) => (form[`${field}_at`].value === editing[field] ? editing.exact[field] : typed(field));
      await request('/api/labels/add', { node: editing.view.ids[0], ...changes, start_at: time('start'), end_at: time('end'), client_time: new Date().toISOString() });
    } else {
      // Unedited times are not resent, so their millisecond precision survives.
      if (form.start_at.value !== editing.start) changes.start_at = typed('start');
      if (form.end_at.value && form.end_at.value !== editing.end) changes.end_at = typed('end');
      await request('/api/labels/correct', { label_id: editing.label.label_id, revision: editing.label.revision, changes, reason: form.reason.value });
    }
    $('#correct').close();
    await poll();
  } catch (error) {
    setText($('#correct-error'), `Not saved: ${error.message}`);
  }
}

async function voidFromDialog() {
  const reason = $('#correct form').reason.value.trim();
  if (!reason) {
    setText($('#correct-error'), 'Say why it is wrong, then press Void.');
    return;
  }
  if (await act('/api/labels/void', { label_id: editing.label.label_id, reason })) $('#correct').close();
}

async function exportSession() {
  const output = $('#export-result');
  setText(output, 'Exporting…');
  try {
    const result = await request('/api/export', { session_id: $('#export-session').value });
    const skipped = result.excluded.map((e) => `${e.label_id} on ${e.node}: ${e.reason.replaceAll('_', ' ')}`);
    setText(output, `Exported ${result.slices} labelled slice(s) to ${result.path}.${skipped.length ? ` Left out: ${skipped.join('; ')}.` : ''}`);
  } catch (error) {
    setText(output, `Export failed: ${error.message}`);
  }
}

function renderAllBoards() {
  const isRunning = (n) => ['starting', 'streaming', 'stale', 'stopping'].includes(n.status);
  const boards = state.nodes.filter((n) => !n.replay);
  const running = boards.filter(isRunning);
  const stopping = running.some((n) => n.status === 'stopping');
  allow($('#start-all'), running.length < boards.length && !stopping);
  allow($('#stop-all'), state.nodes.some((n) => isRunning(n) && n.status !== 'stopping'));
  const streaming = running.filter((n) => n.status === 'streaming').length;
  setText($('#all-status'), running.length
    ? `${running.length} of ${boards.length} boards capturing · ${streaming} streaming`
    : 'No board is capturing');
}

function render() {
  setText($('#version'), `v${state.version}`);
  renderAllBoards();
  const recording = state.nodes.some((n) => !n.replay && ['starting', 'streaming', 'stale', 'stopping'].includes(n.status));
  activity.sessions(state.sessions, recording ? state.session_id : null);
  renderRooms();
  for (const node of state.nodes) renderCard(node);
  renderDrafts();
  renderLabels();
  renderSessions();
  connectionWatch();
  drawAll();
}

const activity = createActivity({
  getState: () => state,
  getPoints: (id) => points.get(id) ?? [],
  now,
  roomOf: (node) => node.room || node.id,
  fetchJson: async (path) => {
    const response = await fetch(path);
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || `request failed (${response.status})`);
    return value;
  },
});
activity.start();

$('#start-all').addEventListener('click', () => act('/api/capture/start-all', {}));
$('#stop-all').addEventListener('click', () => act('/api/capture/stop-all', {}));
$('#undo').addEventListener('click', () => state?.undo && act('/api/labels/undo', { action_id: state.undo.action_id }));
$('#export').addEventListener('click', exportSession);
$('#correct form').addEventListener('submit', saveCorrection);
$('#correct form').presence.addEventListener('change', syncCorrectionFields);
$('#correct-cancel').addEventListener('click', () => $('#correct').close());
$('#correct-void').addEventListener('click', voidFromDialog);
$('#metric').addEventListener('change', drawAll);
for (const button of document.querySelectorAll('#ranges button')) {
  button.addEventListener('click', () => {
    range = Number(button.dataset.range);
    for (const other of document.querySelectorAll('#ranges button')) other.setAttribute('aria-pressed', String(other === button));
    drawAll();
  });
}
window.addEventListener('resize', drawAll);
window.addEventListener('keydown', (event) => { if (event.key === 'Escape') { hoverTime = null; $('#tooltip').hidden = true; } });

setInterval(poll, POLL_MS);
setInterval(connectionWatch, 500);
poll();
