// CSI Lab console. Traces describe radio-channel change; only the operator says who is there.
const POLL_MS = 1000;
const LOST_AFTER_MS = 4000;
const HISTORY_S = 600;
const GUTTER = 44; // shared left margin keeps every track on one time axis

const TRACKS = [
  { key: 'report', title: 'Operator report', height: 24 },
  { key: 'variability', title: 'Channel activity — within-window variation (log amplitude)', height: 56, unit: 3 },
  { key: 'shift', title: 'Channel change — shift from previous window (log amplitude)', height: 56, unit: 3 },
  { key: 'level', title: 'Signal level — median log amplitude', height: 48, unit: 2, floating: true },
  { key: 'fps', title: 'Frames per second', height: 40, unit: 1 },
  { key: 'profile', title: 'Signal by subcarrier index — darker blue is weaker (log amplitude)', height: 72 },
];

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
const points = new Map();
const cards = new Map();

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

  const note = el('input', { class: 'note', maxlength: '500', placeholder: 'Optional note (where, facing what…)', 'aria-label': `Note for ${node.id}` });
  const report = async (presence, posture, extra = {}) => {
    const done = await act('/api/labels/start', { node: node.id, presence, posture, note: note.value, client_time: new Date().toISOString(), ...extra });
    if (done) note.value = '';
    return done;
  };
  card.current = el('p', { class: 'current' });
  card.choices = {};
  const choice = (key, text, onclick) => {
    card.choices[key] = el('button', { type: 'button', class: 'action report', 'aria-pressed': 'false', 'data-report': key, onclick }, text);
    return card.choices[key];
  };
  const emptyCheck = el('input', { type: 'checkbox' });
  const emptyStart = el('button', { type: 'button', class: 'action', 'data-off': '1', onclick: async () => {
    if (await report('empty', null, { confirmed_empty: emptyCheck.checked })) closeEmpty();
  } }, 'Start “room empty”');
  const emptyBox = el('div', { class: 'confirm-empty' },
    el('label', {}, emptyCheck, ' I checked: no person or pet is in this node’s room now'),
    emptyStart, el('button', { type: 'button', onclick: () => closeEmpty() }, 'Cancel'));
  emptyBox.hidden = true;
  const closeEmpty = () => { emptyBox.hidden = true; emptyCheck.checked = false; allow(emptyStart, false); };
  emptyCheck.addEventListener('change', () => allow(emptyStart, emptyCheck.checked));
  card.end = el('button', { type: 'button', class: 'action end', onclick: () => card.openLabel && act('/api/labels/end', { label_id: card.openLabel.label_id }) }, 'End label');

  card.reporting = el('div', { class: 'reporting' }, card.current,
    el('div', { class: 'buttons' }, el('span', {}, 'Person:'),
      choice('seated', 'Seated', () => report('person_present', 'seated')),
      choice('standing', 'Standing', () => report('person_present', 'standing')),
      choice('still', 'Still', () => report('person_present', 'still')),
      choice('moving', 'Moving', () => report('person_present', 'moving')),
      choice('empty', 'Room empty…', () => { emptyBox.hidden = false; }),
      choice('unknown', 'Unknown', () => report('unknown', null)),
      card.end, note),
    emptyBox);
  if (node.replay) card.reporting = el('p', { class: 'reporting' }, 'Replay of a stored capture: live labeling is off for this card.');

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
    card.error, tiles, card.reporting,
    el('p', { class: 'algorithm-note' }, 'Person presence: UNKNOWN — no calibrated model. Blue traces show radio-channel change only.'),
    tracks, card.table);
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

  if (!node.replay) {
    const open = state.labels.find((l) => l.node === node.id && l.status === 'active' && !l.end_at);
    card.openLabel = open;
    setText(card.current, open
      ? `You report: ${reportText(open)} — since ${dayTime(open.start_at)} (${duration(now() - Date.parse(open.start_at) / 1000)})${now() - Date.parse(open.start_at) / 1000 > STILL_TRUE_AFTER_S ? ' — still true? End or correct it if not' : ''}${open.note ? ` · “${open.note}”` : ''}${running ? '' : ' · no capture running, so no CSI matches this'}`
      : 'No report: this time is unlabeled (not “empty”).');
    for (const [key, button] of Object.entries(card.choices)) {
      const active = open && (open.presence === 'person_present' ? open.posture === key : open.presence === key);
      button.setAttribute('aria-pressed', String(Boolean(active)));
      allow(button, true);
    }
    allow(card.end, Boolean(open));
  }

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

function drawCard(card) {
  const style = getComputedStyle(document.documentElement);
  const color = (name) => style.getPropertyValue(name).trim();
  const end = now(), start = end - range, bucket = state.bucket_seconds;
  const history = (points.get(card.id) ?? []).filter((p) => p.t + bucket >= start);
  const labels = state.labels.filter((l) => l.node === card.id && l.status === 'active');
  const x = (time, width) => GUTTER + ((time - start) / range) * (width - GUTTER);

  for (const track of TRACKS) {
    const { context, width, height } = prepare(card.canvases[track.key]);
    context.strokeStyle = color('--grid');
    context.fillStyle = color('--muted');
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(GUTTER, height - 0.5);
    context.lineTo(width, height - 0.5);
    context.stroke();
    context.save();
    const clip = () => { context.beginPath(); context.rect(GUTTER, 0, width - GUTTER, height); context.clip(); };

    if (track.key === 'report') {
      clip();
      for (const label of labels) {
        const from = x(Date.parse(label.start_at) / 1000, width);
        const to = x(label.end_at ? Date.parse(label.end_at) / 1000 : end, width);
        if (to < GUTTER) continue;
        const left = Math.max(GUTTER, from), size = Math.max(2, to - left - 2);
        context.fillStyle = color('--operator');
        context.strokeStyle = color('--operator');
        context.lineWidth = 2;
        if (label.presence === 'person_present') {
          context.fillRect(left, 2, size, height - 4);
          context.fillStyle = '#111';
        } else {
          // Hollow and dashed forms keep empty and unknown distinct without color.
          context.setLineDash(label.presence === 'unknown' ? [4, 3] : []);
          context.strokeRect(left + 1, 3, Math.max(1, size - 2), height - 6);
          context.setLineDash([]);
          context.fillStyle = color('--ink');
        }
        const text = shortReport(label) + (label.end_at ? '' : ' (ongoing)');
        if (size > context.measureText(text).width + 8) context.fillText(text, left + 4, height / 2 + 3.5);
      }
    } else if (track.key === 'profile') {
      clip();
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
    } else {
      const values = history.map((p) => p[track.key]).filter((v) => v != null);
      if (values.length) {
        let top = Math.max(...values), bottom = track.floating ? Math.min(...values) : 0;
        const floor = { variability: 0.1, shift: 0.1, level: 0.2, fps: 5 }[track.key];
        if (top - bottom < floor) top = bottom + floor;
        context.fillText(top.toFixed(track.unit === 1 ? 0 : track.unit === 2 ? 1 : 2), 2, 9);
        context.fillText(bottom.toFixed(track.unit === 1 ? 0 : track.unit === 2 ? 1 : 2), 2, height - 2);
        const y = (value) => height - 3 - ((value - bottom) / (top - bottom)) * (height - 8);
        clip();
        context.strokeStyle = color('--algorithm');
        context.fillStyle = color('--algorithm');
        context.lineWidth = 2;
        context.lineJoin = context.lineCap = 'round';
        let previous = null;
        for (const point of history) {
          const value = point[track.key];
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
      }
    }
    context.restore();
    if (hoverTime != null && hoverTime >= start) {
      context.strokeStyle = color('--muted');
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(x(hoverTime, width), 0);
      context.lineTo(x(hoverTime, width), height);
      context.stroke();
    }
    const latest = [...history].reverse().find((p) => p[track.key] != null && end - p.t < 3 * bucket);
    setText(card.outputs[track.key], ['report', 'profile'].includes(track.key) ? ''
      : latest ? number(latest[track.key], track.unit === 1 ? 1 : track.unit === 2 ? 2 : 3) : 'no current value');
  }

  const { context, width } = prepare(card.axis);
  context.fillStyle = color('--muted');
  const step = range <= 120 ? 30 : range <= 300 ? 60 : 120;
  for (let tick = Math.ceil(start / step) * step; tick <= end; tick += step) {
    const at = x(tick, width);
    if (at < width - 40) context.fillText(clockTime(tick * 1000).slice(0, 5), Math.max(GUTTER, at - 12), 11);
  }
}

function drawAll() {
  if (state) for (const card of cards.values()) drawCard(card);
}

function hover(event, id) {
  if (!state) return;
  const box = event.currentTarget.getBoundingClientRect();
  const fraction = (event.clientX - box.left - GUTTER) / (box.width - GUTTER);
  if (fraction < 0 || fraction > 1) return;
  hoverTime = now() - range + fraction * range;
  const point = (points.get(id) ?? []).find((p) => hoverTime >= p.t && hoverTime < p.t + state.bucket_seconds);
  const label = state.labels.find((l) => l.node === id && l.status === 'active'
    && Date.parse(l.start_at) / 1000 <= hoverTime && (!l.end_at || Date.parse(l.end_at) / 1000 >= hoverTime));
  const lines = [`${id} · ${clockTime(hoverTime * 1000)}`, `Your report: ${label ? reportText(label) : 'unlabeled'}`];
  lines.push(point ? `Variation ${number(point.variability, 3)}\nChange ${number(point.shift, 3)}\nLevel ${number(point.level, 2)}\nFrames/s ${number(point.fps)}`
    : 'No CSI window here');
  if (point?.reason) lines.push(point.reason.replaceAll('_', ' '));
  const tip = $('#tooltip');
  tip.textContent = lines.join('\n');
  tip.hidden = false;
  tip.style.left = `${Math.min(event.clientX + 14, window.innerWidth - tip.offsetWidth - 8)}px`;
  tip.style.top = `${Math.min(event.clientY + 14, window.innerHeight - tip.offsetHeight - 8)}px`;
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
  const rows = [...state.labels].reverse().slice(0, 100);
  const signature = rows.map((l) => `${l.label_id}:${l.revision}`).join();
  if (signature !== tableShown) {
    tableShown = signature;
    body.replaceChildren(...rows.map((label) => {
      const active = label.status === 'active';
      const how = [label.provenance.kind === 'operator_live' ? 'live click' : 'confirmed statement'];
      if (label.provenance.times_corrected) how.push('times corrected');
      if (label.synthetic) how.push('SYNTHETIC node');
      if (label.status === 'void') how.push('voided');
      return el('tr', { class: label.status, 'data-label': label.label_id },
        el('td', {}, label.node), el('td', {}, reportText(label)), el('td', {}, dayTime(label.start_at)),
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
  syncCorrectionFields();
  setText($('#correct-error'), '');
  $('#correct').showModal();
}

function syncCorrectionFields() {
  const form = $('#correct form');
  form.posture.closest('label').hidden = form.presence.value !== 'person_present';
  form.confirmed_empty.closest('label').hidden = form.presence.value !== 'empty';
}

async function saveCorrection(event) {
  event.preventDefault();
  const form = event.target;
  const presence = form.presence.value;
  const changes = { presence, note: form.note.value };
  if (presence === 'person_present') changes.posture = form.posture.value;
  if (presence === 'empty') changes.confirmed_empty = form.confirmed_empty.checked;
  // Unedited times are not resent, so their millisecond precision survives.
  if (form.start_at.value !== editing.start) changes.start_at = new Date(form.start_at.value).toISOString();
  if (form.end_at.value && form.end_at.value !== editing.end) changes.end_at = new Date(form.end_at.value).toISOString();
  try {
    if (!connected()) throw new Error('the console is disconnected');
    await request('/api/labels/correct', { label_id: editing.label.label_id, revision: editing.label.revision, changes, reason: form.reason.value });
    $('#correct').close();
    await poll();
  } catch (error) {
    setText($('#correct-error'), `Not saved: ${error.message}`);
  }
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
  renderAllBoards();
  for (const node of state.nodes) renderCard(node);
  renderDrafts();
  renderLabels();
  renderSessions();
  connectionWatch();
  drawAll();
}

$('#start-all').addEventListener('click', () => act('/api/capture/start-all', {}));
$('#stop-all').addEventListener('click', () => act('/api/capture/stop-all', {}));
$('#undo').addEventListener('click', () => state?.undo && act('/api/labels/undo', { action_id: state.undo.action_id }));
$('#export').addEventListener('click', exportSession);
$('#correct form').addEventListener('submit', saveCorrection);
$('#correct form').presence.addEventListener('change', syncCorrectionFields);
$('#correct-cancel').addEventListener('click', () => $('#correct').close());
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
