// Browser acceptance for the console. Every capture and label here is SYNTHETIC.
//
//   npm install --prefix /some/scratch playwright-core@1.59.1
//   PLAYWRIGHT_CORE=/some/scratch/node_modules/playwright-core node tests/ui/check_console.mjs [shots-dir]
//
// Uses the managed Playwright server (PW_ENDPOINT, default ws://bench:3001/) and
// exposes this host's loopback to it, so the console is never opened to a network.
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import assert from 'node:assert/strict';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const repo = resolve(import.meta.dirname, '../..');
const endpoint = process.env.PW_ENDPOINT || 'ws://bench:3001/';
const port = Number(process.env.CSI_TEST_PORT || 18793);
const shots = process.argv[2];
if (shots) mkdirSync(shots, { recursive: true });
const work = mkdtempSync(join(tmpdir(), 'csi-ui-'));
const data = join(work, 'data');

// A synthetic capture for the replay card.
const replay = join(work, 'replay');
// Piped live, so the recorded ingestion times are paced like a real capture.
const imported = spawnSync('bash', ['-c', 'set -o pipefail; python3 -m csi_lab.synthetic_stream --duration 8 --rate 20 | ' +
  'python3 -m csi_lab capture --input - --synthetic --output "$0" --node stored --session stored --label unlabeled', replay], { cwd: repo });
assert.equal(imported.status, 0, String(imported.stderr));

// A finished two-board session with a synthetic burst from 60 s to 80 s, for the activity replay.
const burstSession = 'rec-20260101T080000Z-burst';
const burstWritten = spawnSync('python3', ['-c', [
  'import json, sys',
  'from pathlib import Path',
  "sys.path.insert(0, 'tests')",
  'import test_activity as t',
  'session = Path(sys.argv[1])',
  "t.write_board(session, 'syn-live', ['02:00:00:00:00:01', '02:00:00:00:00:02', '02:00:00:00:00:03'], bursts={i: [(60, 80)] for i in range(3)})",
  "t.write_board(session, 'syn-quiet', ['02:00:00:00:00:05'])",
  "(session / 'session.json').write_text(json.dumps({'nodes': [{'id': 'syn-live', 'room': 'synthetic office'}, {'id': 'syn-quiet', 'room': 'synthetic closet'}]}))",
].join('\n'), join(data, 'sessions', burstSession)], { cwd: repo });
assert.equal(burstWritten.status, 0, String(burstWritten.stderr));

writeFileSync(join(work, 'nodes.json'), JSON.stringify({ nodes: [
  // Two boards in one room: a single report must cover both.
  { id: 'syn-live', transport: 'synthetic', room: 'synthetic office', rate: 20 },
  { id: 'syn-quiet', transport: 'synthetic', room: 'synthetic office', rate: 20, silence_after: 6 },
] }));
writeFileSync(join(work, 'statement.json'), JSON.stringify({ statement: 'SYNTHETIC: I am sitting near syn-live', node: 'syn-live',
  presence: 'person_present', posture: 'seated', recorded_at: new Date().toISOString(), observed_at: null }));

const start = (config, extra) => spawn('python3', ['-m', 'csi_lab.console', 'serve', '--data', data, '--config', config,
  ...extra, '--port', String(port), '--min-free-gb', '0'], { cwd: repo, stdio: ['ignore', 'inherit', 'inherit'] });
const halt = () => new Promise((done) => {
  if (server.exitCode !== null || server.signalCode !== null) return done();
  server.once('exit', done);
  server.kill('SIGTERM');
});
let server = start(join(work, 'nodes.json'),
  ['--replay', `syn-replay=${replay}`, '--intake', join(work, 'statement.json')]);

const results = [];
const check = (name) => { results.push(name); console.log(`PASS ${name}`); };
let browser;
try {
  for (let i = 0; ; i++) {
    try { if ((await fetch(`http://127.0.0.1:${port}/api/state`)).ok) break; } catch { /* starting */ }
    assert.ok(i < 100, 'console did not start');
    await new Promise((done) => setTimeout(done, 100));
  }
  browser = await chromium.connect(endpoint, { exposeNetwork: '<loopback>' });
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  page.setDefaultTimeout(30000);
  const problems = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => { if (message.type() === 'error') problems.push(`console: ${message.text()}`); });
  await page.goto(`http://127.0.0.1:${port}/`);

  await page.waitForFunction(() => !!document.getElementById('agentation-root'));
  // Agentation 3.x renders its toolbar through a portal beside the root.
  await page.waitForFunction(() => !!document.querySelector('[data-agentation-portal] *'));
  check('Agentation mounted (#agentation-root and its toolbar)');

  const live = page.locator('#node-syn-live');
  const quiet = page.locator('#node-syn-quiet');
  const status = (card) => card.locator('.status');
  const room = page.locator('#room-synthetic-office');
  const pressed = (key) => room.locator(`[data-report="${key}"]`);
  const current = (text) => room.locator('.current').filter({ hasText: text });
  const apiState = async () => (await fetch(`http://127.0.0.1:${port}/api/state`)).json();
  const openDetails = (card) => card.locator('details.signal > summary').click();
  // Centred first: the pinned start/stop bar would otherwise cover the lane.
  const lane = async () => {
    const canvas = room.locator('canvas.states');
    await canvas.evaluate((node) => node.scrollIntoView({ block: 'center' }));
    const box = await canvas.boundingBox();
    const at = (fraction, row) => [box.x + 64 + fraction * (box.width - 64), box.y + row * 14 + 7];
    return { at };
  };
  await status(live).filter({ hasText: 'Not started' }).waitFor();
  const version = /^version = "(.+)"$/m.exec(readFileSync(join(repo, 'pyproject.toml'), 'utf8'))[1];
  await page.locator('#version').filter({ hasText: `v${version}` }).waitFor();
  assert.match(await live.innerText(), /Person presence: UNKNOWN/);
  assert.match(await live.innerText(), /SYNTHETIC/);
  assert.match(await room.innerText(), /unlabeled \(not “empty”\)/);
  assert.equal(await page.locator('.room-lanes').count(), 1, 'a replay has no room row');
  check('idle cards show unknown presence, synthetic tag and unlabeled time');

  await page.locator('#start-all:enabled').click();
  await status(live).filter({ hasText: 'Streaming' }).waitFor();
  await page.locator('#all-status').filter({ hasText: '2 of 2 boards capturing' }).waitFor();
  assert.match(await status(page.locator('#node-syn-replay')).innerText(), /Not started/);
  assert.ok(await page.locator('#start-all').isDisabled());
  check('Start all boards captures every board except replays');

  // Prior statement: a draft until confirmed, never backdated.
  assert.match(await page.locator('#drafts').innerText(), /time it was observed is unknown/);
  assert.equal(await page.locator('#labels tbody tr').count(), 0);
  const beforeConfirm = Date.now();
  await page.locator('button.confirm-draft').click();
  await current('seated').waitFor();
  const afterConfirm = await (await fetch(`http://127.0.0.1:${port}/api/state`)).json();
  assert.ok(Date.parse(afterConfirm.labels[0].start_at) >= beforeConfirm - 2000);
  assert.equal(afterConfirm.labels[0].provenance.kind, 'operator_confirmed_statement');
  await page.locator('#drafts').waitFor({ state: 'hidden' });
  check('statement draft needs confirmation and starts at confirmation time');

  await pressed('standing').click();
  await current('standing').waitFor();
  assert.equal(await pressed('standing').getAttribute('aria-pressed'), 'true');
  const covered = (await apiState()).labels.filter((l) => l.posture === 'standing');
  assert.deepEqual(covered.map((l) => l.node).sort(), ['syn-live', 'syn-quiet']);
  assert.equal(new Set(covered.map((l) => l.group_id)).size, 1);
  assert.equal(await page.locator('#labels tbody tr').count(), 2);
  await page.waitForTimeout(12000); // Longer than both transition margins.
  await room.locator('button.end').click();
  await current('No report').waitFor();
  check('start, switch posture and stop a report');

  await pressed('empty').click();
  const startEmpty = room.getByRole('button', { name: 'Start “room empty”' });
  assert.ok(await startEmpty.isDisabled(), 'empty must need explicit confirmation');
  await room.locator('.confirm-empty input[type=checkbox]').check();
  await startEmpty.click();
  await current('room empty (confirmed)').waitFor();
  check('empty requires an explicit confirmation');

  await page.locator('#undo').click();
  await current('No report').waitFor();
  assert.equal(await page.locator('#labels tbody tr.void').count(), 1);
  check('undo voids the mistaken report and keeps it visible');

  const standingRow = page.locator('#labels tbody tr').filter({ hasText: 'standing' });
  await standingRow.locator('button.correct').click();
  const dialog = page.locator('#correct');
  await dialog.locator('select[name=posture]').selectOption('still');
  await dialog.getByRole('button', { name: 'Save correction' }).click();
  assert.ok(await dialog.isVisible(), 'a correction needs a reason');
  await dialog.locator('input[name=reason]').fill('synthetic: wrong posture clicked');
  await dialog.getByRole('button', { name: 'Save correction' }).click();
  await dialog.waitFor({ state: 'hidden' });
  await page.locator('#labels tbody tr').filter({ hasText: 'still' }).waitFor();
  check('correction with a reason is applied');

  page.once('dialog', (prompt) => prompt.accept('synthetic: void test'));
  await page.locator('#labels tbody tr').filter({ hasText: 'seated' }).locator('button.void').click();
  await page.waitForFunction(() => document.querySelectorAll('#labels tbody tr.void').length === 2);
  check('void with a reason');

  // Drag over a stretch before anything was reported, on the "Empty" row.
  const before = (await apiState()).labels.length;
  let { at } = await lane();
  await page.mouse.move(...at(0.2, 4));
  await page.mouse.down();
  await page.mouse.move(...at(0.4, 4), { steps: 5 });
  await page.mouse.up();
  await dialog.filter({ hasText: 'what was true then' }).waitFor();
  assert.equal(await dialog.locator('select[name=presence]').inputValue(), 'empty');
  await dialog.getByRole('button', { name: 'Save report' }).click();
  assert.ok(await dialog.isVisible(), 'a past empty room needs the tick too');
  assert.equal((await apiState()).labels.length, before);
  await dialog.locator('input[name=confirmed_empty]').check();
  await dialog.getByRole('button', { name: 'Save report' }).click();
  await dialog.waitFor({ state: 'hidden' });
  const added = (await apiState()).labels.filter((l) => l.provenance.kind === 'operator_retrospective');
  assert.equal(added.length, 2);
  assert.equal((await apiState()).labels.length, before + 2);
  const length = (Date.parse(added[0].end_at) - Date.parse(added[0].start_at)) / 1000;
  assert.ok(length > 45 && length < 75, `dragged a fifth of five minutes, got ${length}s`);
  await page.locator('#labels tbody tr').filter({ hasText: 'marked afterwards' }).waitFor();
  check('dragging the timeline marks a past interval for every board in the room');

  ({ at } = await lane());
  await page.mouse.click(...at(0.3, 4));
  await dialog.filter({ hasText: 'Correct a report' }).waitFor();
  await dialog.getByRole('button', { name: 'Void this report' }).click();
  assert.ok(await dialog.isVisible(), 'voiding needs a reason');
  await dialog.locator('input[name=reason]').fill('synthetic: dragged by mistake');
  await dialog.getByRole('button', { name: 'Void this report' }).click();
  await dialog.waitFor({ state: 'hidden' });
  assert.ok((await apiState()).labels.filter((l) => l.provenance.kind === 'operator_retrospective')
    .every((l) => l.status === 'void'));
  check('clicking a bar opens it, and voiding needs a reason');

  await status(quiet).filter({ hasText: 'STALE' }).waitFor();
  assert.equal(await quiet.locator('[data-tile=fps]').innerText(), '—');
  check('a silent node is shown stale with no current rate');

  const replayCard = page.locator('#node-syn-replay');
  await replayCard.getByRole('button', { name: 'Start capture' }).click();
  await status(replayCard).filter({ hasText: 'Streaming' }).waitFor();
  await openDetails(replayCard);
  await replayCard.locator('.track-title output').filter({ hasText: /^\d/ }).first().waitFor();
  assert.match(await replayCard.innerText(), /REPLAY[\s\S]*cannot be labelled/);
  assert.equal(await replayCard.locator('[data-report]').count(), 0);
  check('replay streams recorded frames at pace, tagged, and cannot be labelled');

  await openDetails(live);
  await page.waitForTimeout(500);
  const painted = await live.locator('canvas').evaluateAll((canvases) => canvases.map((canvas) => {
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let count = 0;
    for (let i = 3; i < pixels.length; i += 4) if (pixels[i]) count++;
    return count;
  }));
  assert.ok(painted.every((count) => count > 100), `blank track: ${painted}`);
  await live.locator('canvas').nth(1).hover({ position: { x: 900, y: 20 } });
  await page.locator('#tooltip').filter({ hasText: 'Your report' }).waitFor();
  const lanes = await room.locator('canvas').evaluateAll((canvases) => canvases.map((canvas) =>
    canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.filter((v, i) => i % 4 === 3 && v).length));
  assert.ok(lanes.length === 3 && lanes.every((count) => count > 100), `blank timeline lane: ${lanes}`);
  ({ at } = await lane());
  await page.mouse.move(...at(0.98, 1));
  await page.locator('#tooltip').filter({ hasText: 'syn-quiet' }).waitFor();
  check('timeline and detail tracks are drawn and report values on hover');
  if (shots) {
    await page.mouse.move(0, 0);
    await page.screenshot({ path: join(shots, 'console-desktop.png'), fullPage: true });
  }

  await page.locator('#stop-all').click();
  for (const card of [live, quiet, replayCard]) {
    await status(card).filter({ hasText: /Stopped|Finished/ }).waitFor();
  }
  await page.locator('#all-status').filter({ hasText: 'No board is capturing' }).waitFor();
  assert.ok(await page.locator('#stop-all').isDisabled());
  check('Stop all boards stops every capture');
  await page.selectOption('#export-session', { index: 0 }); // The newest, not the stored fixture the page kept selected.
  await page.locator('#export').click();
  await page.locator('#export-result').filter({ hasText: 'Exported' }).waitFor();
  const exports = join(data, 'exports');
  const manifest = JSON.parse(readFileSync(join(exports, readdirSync(exports)[0], 'manifest.json'), 'utf8'));
  assert.ok(manifest.slices.length >= 1 && manifest.synthetic, JSON.stringify({ ...manifest, slices: manifest.slices.length, dirs: readdirSync(exports) }).slice(0, 700));
  assert.ok(manifest.slices.every((s) => s.label === 'person_present:still'), JSON.stringify(manifest.slices));
  assert.equal(manifest.clock.transition_margin_s, 5);
  check('stop capture and export the labelled interval with margins');

  // Activity view: live boards, then a stored session replayed at the burst.
  const canvas = page.locator('#activity-canvas');
  await page.waitForFunction(() => document.getElementById('activity-canvas').dataset.boards === '2');
  assert.match(await page.locator('#activity').innerText(), /not where a person is/i);
  check('activity view draws one emitter per live board and says what a particle means');

  await page.selectOption('#activity-source', burstSession);
  await page.locator('#activity-note').filter({ hasText: 'Not a person detector' }).waitFor();
  const burstAt = Date.UTC(2026, 0, 1, 8, 0, 70) / 1000;
  await page.locator('#activity-scrub').evaluate((node, value) => {
    node.value = String(value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
  }, burstAt);
  await page.locator('#activity-readout li[data-level="well above normal"]').filter({ hasText: 'syn-live' }).waitFor();
  assert.match(await page.locator('#activity-readout li').filter({ hasText: 'syn-quiet' }).first().innerText(), /: normal/);
  await page.waitForFunction(() => Number(document.getElementById('activity-canvas').dataset.particles) > 0);
  assert.equal(await canvas.evaluate((node) => node.dataset.boards), '2');
  if (shots) await canvas.screenshot({ path: join(shots, 'activity-burst.png') });
  const turnedFrom = await canvas.screenshot();
  await canvas.dispatchEvent('pointerdown', { clientX: 300, clientY: 150, pointerId: 1 });
  await canvas.dispatchEvent('pointermove', { clientX: 380, clientY: 150, pointerId: 1 });
  await canvas.dispatchEvent('pointerup', { pointerId: 1 });
  await page.waitForTimeout(300);
  assert.notDeepEqual(await canvas.screenshot(), turnedFrom, 'dragging should turn the scene');
  check('a stored session replays: the burst board is well above normal, the quiet board normal, particles appear and the scene turns');

  await page.selectOption('#activity-source', 'live');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(1200);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, `page scrolls sideways on a phone by ${overflow}px`);
  if (shots) await page.screenshot({ path: join(shots, 'console-phone.png') });
  check('phone width has no sideways page scroll');

  assert.deepEqual(problems, []);
  check('no script, CSP or console errors');

  await halt();
  await page.locator('#disconnected').waitFor({ state: 'visible' });
  assert.ok(await pressed('seated').isDisabled(), 'labels must be disabled while disconnected');
  assert.match(await page.locator('#connection').innerText(), /Disconnected/);
  if (shots) await page.screenshot({ path: join(shots, 'console-disconnected.png') });
  check('disconnect is obvious and blocks labeling');

  // A restarted console with fewer nodes must not leave old cards looking live.
  writeFileSync(join(work, 'fewer.json'), JSON.stringify({ nodes: [{ id: 'syn-live', transport: 'synthetic' }] }));
  server = start(join(work, 'fewer.json'), []);
  await page.locator('#node-syn-quiet').waitFor({ state: 'detached' });
  await page.locator('#disconnected').waitFor({ state: 'hidden' });
  await page.locator('#labels tbody tr').filter({ hasText: 'still' }).waitFor();
  check('a restart reloads the page and keeps the label history');
  console.log(`\n${results.length} browser checks passed`);
} finally {
  await browser?.close();
  await halt();
  rmSync(work, { recursive: true, force: true });
}
