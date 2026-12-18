// Particle scene of detected radio-channel change, drawn in 3D so it can be turned and zoomed.
//
// One emitter per board. A particle means "this board's channel changed more than
// usual". The rooms and boards are a schematic: they are not at measured positions,
// and a particle's place inside its room box is decoration, because the data carries
// no position. Operator reports are drawn apart from it, as an orange room outline.

const BASE_MS = 1000;              // scores and the text readout refresh once a second
const LIVE_BASELINE_POINTS = 300;  // ten minutes of two-second points
const MIN_BASELINE_POINTS = 30;
const RECENT_POINTS = 15;          // the newest thirty seconds are not part of "normal"
const SCALE_FLOOR = 0.1;
const STALE_S = 6;
const CALM_BELOW = 2;
const STRONG_FROM = 4;
const MAX_PARTICLES = 1500;
const SPEEDS = [1, 4, 16, 60];
const ROOM = { w: 3.2, d: 2.6, h: 2.4, gap: 0.8 };  // metres, schematic only
const BOARD_HEIGHT = 1.0;

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

// The newest point against the same board's own recent normal. Same idea as the stored-session score.
export function liveScore(points, nowSeconds, bucket = 2) {
  const usable = points.filter((p) => p.variability != null);
  const last = usable[usable.length - 1];
  if (!last || nowSeconds - (last.t + bucket) > STALE_S) return { score: null, reason: 'no data' };
  const history = usable.slice(-LIVE_BASELINE_POINTS, -1).slice(0, -RECENT_POINTS).map((p) => p.variability);
  if (history.length < MIN_BASELINE_POINTS) return { score: null, reason: 'learning its normal' };
  const centre = median(history);
  const spread = Math.max(1.4826 * median(history.map((v) => Math.abs(v - centre))), SCALE_FLOOR * Math.abs(centre), 1e-6);
  return { score: (last.variability - centre) / spread, reason: null };
}

export const level = (score) => (score == null ? 'unknown' : score >= STRONG_FROM ? 'well above normal'
  : score >= CALM_BELOW ? 'above normal' : 'normal');

export function createActivity({ getState, getPoints, now, fetchJson, roomOf }) {
  const $ = (id) => document.getElementById(id);
  const canvas = $('activity-canvas');
  const source = $('activity-source');
  const play = $('activity-play');
  const speed = $('activity-speed');
  const scrub = $('activity-scrub');
  const clock = $('activity-time');
  const readout = $('activity-readout');
  const note = $('activity-note');
  const still = matchMedia('(prefers-reduced-motion: reduce)');

  let replay = null;     // {session_id, boards, start, end, step_seconds, meaning}
  let position = 0;      // seconds since the epoch, replay only
  let playing = false;
  let polling = null;
  let particles = [];
  let owed = {};         // fractional particles owed per board
  let last = performance.now();
  let scores = {};       // board id -> {score, links, reason}
  let view = { yaw: 0.55, pitch: 0.5, distance: 32 };

  speed.replaceChildren(...SPEEDS.map((s) => Object.assign(document.createElement('option'), { value: s, textContent: `${s}×` })));
  const live = () => source.value === 'live';

  const boardsNow = () => (getState()?.nodes ?? []).filter((n) => !n.replay).map((n) => ({ id: n.id, room: roomOf(n) }));
  const boardsReplay = () => Object.entries(replay?.boards ?? {}).map(([id, b]) => ({ id, room: b.room || id }));
  const boards = () => (live() ? boardsNow() : boardsReplay());

  function seriesAt(id, time) {
    const series = replay.boards[id].series;
    let low = 0;
    let high = series.length - 1;
    while (low <= high) {
      const mid = (low + high) >> 1;
      if (series[mid][0] > time) high = mid - 1;
      else if (series[mid][0] + replay.step_seconds <= time) low = mid + 1;
      else return { score: series[mid][1], links: series[mid][2], reason: null };
    }
    return { score: null, links: 0, reason: 'no data at this moment' };
  }

  function computeScores() {
    scores = {};
    if (live()) {
      for (const board of boardsNow()) scores[board.id] = liveScore(getPoints(board.id), now(), getState().bucket_seconds);
    } else if (replay) {
      for (const board of boardsReplay()) scores[board.id] = seriesAt(board.id, position);
    }
  }

  // Rooms in a row on the floor; boards spread along the front of their room.
  function scene() {
    const list = boards();
    const order = [...new Set(list.map((b) => b.room))];
    const total = order.length * ROOM.w + (order.length - 1) * ROOM.gap;
    const rooms = order.map((name, index) => {
      const x0 = -total / 2 + index * (ROOM.w + ROOM.gap);
      const here = list.filter((b) => b.room === name);
      return { name, x0, x1: x0 + ROOM.w, z0: -ROOM.d / 2, z1: ROOM.d / 2,
        boards: here.map((b, i) => ({ ...b, pos: [x0 + ROOM.w * (i + 1) / (here.length + 1), BOARD_HEIGHT, 0] })) };
    });
    return { rooms, span: Math.max(total, ROOM.d) };
  }

  function reportsIn(room, time) {
    const ids = new Set(boards().filter((b) => b.room === room).map((b) => b.id));
    return (getState()?.labels ?? []).filter((l) => l.status === 'active' && l.presence === 'person_present' && ids.has(l.node)
      && Date.parse(l.start_at) / 1000 <= time && (!l.end_at || Date.parse(l.end_at) / 1000 >= time));
  }

  const colour = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();

  function spawn(board, room, score, dt) {
    if (still.matches || score == null || score < CALM_BELOW) return;
    owed[board.id] = (owed[board.id] ?? 0) + Math.min(140, 9 * (score - CALM_BELOW + 1)) * dt;
    while (owed[board.id] >= 1 && particles.length < MAX_PARTICLES) {
      owed[board.id] -= 1;
      const theta = Math.random() * Math.PI * 2;
      const lift = Math.random() * 2 - 1;
      const flat = Math.sqrt(1 - lift * lift);
      const pace = 0.15 + Math.random() * 0.45;
      particles.push({ board: board.id, room: room.name, p: [...board.pos],
        v: [Math.cos(theta) * flat * pace, lift * pace, Math.sin(theta) * flat * pace],
        life: 1.2 + Math.random() * 1.8, age: 0, strength: Math.min(1, score / 8) });
    }
  }

  function camera(width, height, span) {
    const cy = Math.cos(view.yaw); const sy = Math.sin(view.yaw);
    const cp = Math.cos(view.pitch); const sp = Math.sin(view.pitch);
    const focal = Math.min(width, height * 1.6) * 3.4;
    const distance = view.distance * Math.max(1, span / 12);
    return (point) => {
      const x = point[0]; const y = point[1] - 1.2; const z = point[2];
      const x1 = x * cy + z * sy; const z1 = -x * sy + z * cy;
      const y1 = y * cp - z1 * sp; const z2 = y * sp + z1 * cp;
      const depth = distance + z2;
      const k = focal / Math.max(0.5, depth);
      return { x: width / 2 + x1 * k, y: height / 2 - y1 * k, k, depth };
    };
  }

  function frame(time) {
    const dt = Math.min(0.1, (time - last) / 1000);
    last = time;
    if (playing && replay) {
      position += dt * Number(speed.value);
      if (position >= replay.end) { position = replay.end; playing = false; play.textContent = 'Play'; }
      scrub.value = String(position);
    }
    draw(dt);
    requestAnimationFrame(frame);
  }

  function edges(room) {
    const c = [[room.x0, 0, room.z0], [room.x1, 0, room.z0], [room.x1, 0, room.z1], [room.x0, 0, room.z1]];
    const top = c.map(([x, , z]) => [x, ROOM.h, z]);
    return [...c.map((p, i) => [p, c[(i + 1) % 4]]), ...top.map((p, i) => [p, top[(i + 1) % 4]]), ...c.map((p, i) => [p, top[i]])];
  }

  function draw(dt) {
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    if (canvas.width !== Math.round(width * dpr)) { canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr); }
    const context = canvas.getContext('2d');
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    context.clearRect(0, 0, width, height);
    const { rooms, span } = scene();
    const to2d = camera(width, height, span);
    const ink = colour('--ink'); const muted = colour('--muted'); const line = colour('--line');
    const blue = colour('--algorithm'); const orange = colour('--operator');
    const time = live() ? now() : position;
    const home = new Map();
    context.font = '12px system-ui, sans-serif';

    const drawables = [];
    for (const room of rooms) {
      const reported = reportsIn(room.name, time).length > 0;
      context.lineWidth = reported ? 2.5 : 1;
      context.strokeStyle = reported ? orange : line;
      context.beginPath();
      for (const [a, b] of edges(room)) {
        const pa = to2d(a); const pb = to2d(b);
        context.moveTo(pa.x, pa.y); context.lineTo(pb.x, pb.y);
      }
      context.stroke();
      const label = to2d([(room.x0 + room.x1) / 2, 0, room.z1 + 0.15]);
      context.fillStyle = reported ? orange : muted;
      context.textAlign = 'center';
      context.fillText(reported ? `${room.name} — you reported: person present` : room.name, label.x, label.y + 14);
      for (const board of room.boards) {
        home.set(board.id, board);
        const { score } = scores[board.id] ?? {};
        spawn(board, room, score, dt);
        drawables.push({ kind: 'board', board, score, ...to2d(board.pos) });
      }
    }
    const byRoom = new Map(rooms.map((r) => [r.name, r]));
    particles = particles.filter((p) => (p.age += dt) < p.life && byRoom.has(p.room));
    for (const p of particles) {
      const room = byRoom.get(p.room);
      const bounds = [[room.x0, room.x1], [0.05, ROOM.h - 0.05], [room.z0, room.z1]];
      for (let axis = 0; axis < 3; axis++) {  // Stay inside the room it came from.
        p.p[axis] += p.v[axis] * dt;
        if (p.p[axis] < bounds[axis][0] + 0.03 || p.p[axis] > bounds[axis][1] - 0.03) p.v[axis] = -p.v[axis];
        p.p[axis] = Math.min(bounds[axis][1] - 0.03, Math.max(bounds[axis][0] + 0.03, p.p[axis]));
      }
      drawables.push({ kind: 'particle', particle: p, ...to2d(p.p) });
    }
    drawables.sort((a, b) => b.depth - a.depth);
    for (const item of drawables) {
      if (item.kind === 'particle') {
        const p = item.particle;
        context.globalAlpha = (1 - p.age / p.life) * (0.25 + 0.65 * p.strength);
        context.fillStyle = blue;
        context.beginPath();
        context.arc(item.x, item.y, Math.max(1, (0.03 + 0.035 * p.strength) * item.k), 0, Math.PI * 2);
        context.fill();
        continue;
      }
      const score = item.score;
      const halo = (0.12 + (score == null ? 0 : Math.min(Math.max(score, 0), 10) * 0.05)) * item.k;
      context.globalAlpha = score == null ? 0.2 : 0.15 + 0.3 * Math.min(1, Math.max(score, 0) / 6);
      context.fillStyle = blue;
      context.beginPath(); context.arc(item.x, item.y, halo, 0, Math.PI * 2); context.fill();
      context.globalAlpha = 1;
      context.fillStyle = score == null ? muted : blue;
      context.beginPath(); context.arc(item.x, item.y, Math.max(3, 0.07 * item.k), 0, Math.PI * 2); context.fill();
      context.fillStyle = ink;
      context.textAlign = 'center';
      context.fillText(item.board.id.replace(/-rx-\d+$/, ''), item.x, item.y - Math.max(10, 0.12 * item.k) - 4);
    }
    context.globalAlpha = 1;
    canvas.dataset.particles = String(particles.length);
    canvas.dataset.boards = String(home.size);
  }

  function describe() {
    computeScores();
    readout.replaceChildren(...boards().map((board) => {
      const result = scores[board.id] ?? { score: null, reason: 'no data' };
      const item = document.createElement('li');
      item.dataset.level = level(result.score);
      item.textContent = result.score == null ? `${board.id} (${board.room}): ${result.reason}`
        : `${board.id} (${board.room}): ${level(result.score)}, score ${result.score.toFixed(1)}`
          + (result.links ? ` across ${result.links} transmitter${result.links === 1 ? '' : 's'}` : '');
      return item;
    }));
    clock.textContent = live() ? 'live' : (replay ? new Date(position * 1000).toLocaleString([], { hour12: false }) : '');
  }

  async function load(session) {
    replay = null;
    particles = [];
    clearTimeout(polling);
    note.textContent = 'Preparing this recording. A long one can take a few minutes the first time.';
    const poll = async () => {
      if (source.value !== session) return;
      let answer;
      try {
        answer = await fetchJson(`/api/activity?session=${encodeURIComponent(session)}`);
      } catch (error) {
        note.textContent = `Could not prepare this recording: ${error.message}`;
        return;
      }
      if (source.value !== session) return;
      if (answer.status === 'computing') { polling = setTimeout(poll, 1500); return; }
      if (answer.status === 'failed') { note.textContent = `Could not prepare this recording: ${answer.error}`; return; }
      if (answer.start == null) { note.textContent = 'This recording has no usable windows.'; return; }
      replay = answer;
      position = replay.start;
      scrub.min = String(replay.start);
      scrub.max = String(replay.end);
      scrub.step = '1';
      scrub.value = String(position);
      note.textContent = `${replay.meaning} The room layout is a schematic.`;
      describe();
    };
    poll();
  }

  function chooseSource() {
    for (const control of [play, speed, scrub]) control.hidden = live();
    playing = false;
    play.textContent = 'Play';
    particles = [];
    owed = {};
    if (live()) {
      replay = null;
      clearTimeout(polling);
      note.textContent = 'Live: each board against its own last ten minutes. It needs about a minute of recording to learn its normal. The room layout is a schematic.';
      describe();
    } else {
      load(source.value);
    }
  }

  function enableTurning() {
    let from = null;
    canvas.addEventListener('pointerdown', (event) => { from = [event.clientX, event.clientY]; canvas.setPointerCapture(event.pointerId); });
    canvas.addEventListener('pointerup', () => { from = null; });
    canvas.addEventListener('pointermove', (event) => {
      if (!from) return;
      view.yaw += (event.clientX - from[0]) * 0.008;
      view.pitch = Math.min(1.4, Math.max(-0.2, view.pitch + (event.clientY - from[1]) * 0.008));
      from = [event.clientX, event.clientY];
    });
    canvas.addEventListener('wheel', (event) => {
      event.preventDefault();
      view.distance = Math.min(90, Math.max(10, view.distance * (event.deltaY > 0 ? 1.1 : 0.9)));
    }, { passive: false });
    canvas.addEventListener('keydown', (event) => {
      const turn = { ArrowLeft: [-0.1, 0], ArrowRight: [0.1, 0], ArrowUp: [0, -0.1], ArrowDown: [0, 0.1] }[event.key];
      if (!turn) return;
      event.preventDefault();
      view.yaw += turn[0];
      view.pitch = Math.min(1.4, Math.max(-0.2, view.pitch + turn[1]));
    });
  }

  return {
    start() {
      source.addEventListener('change', chooseSource);
      play.addEventListener('click', () => {
        if (!replay) return;
        if (position >= replay.end) position = replay.start;
        playing = !playing;
        play.textContent = playing ? 'Pause' : 'Play';
      });
      scrub.addEventListener('input', () => { position = Number(scrub.value); describe(); });
      enableTurning();
      chooseSource();
      setInterval(describe, BASE_MS);
      requestAnimationFrame(frame);
    },
    // The select holds "live" and the finished sessions, newest first.
    sessions(ids, recording) {
      const wanted = ['live', ...ids.filter((id) => id !== recording)];
      if (wanted.join() === [...source.options].map((o) => o.value).join()) return;
      const current = source.value;
      source.replaceChildren(...wanted.map((id) => Object.assign(document.createElement('option'),
        { value: id, textContent: id === 'live' ? 'Live' : `Recording ${id.replace(/^rec-/, '')}` })));
      if (wanted.includes(current)) source.value = current;
      else chooseSource();
    },
  };
}
