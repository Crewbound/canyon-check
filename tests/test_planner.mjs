// Checks how the leave-home planner behaves, not its exact guesses. Needs only Node: node --test tests/test_planner.mjs
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const P = createRequire(import.meta.url)('../planner.js');
const W = '6200 S to Alta', S = '9000 S to Alta', DAY = '2027-03-10'; // a Wednesday
const isBusy = d => [0, 6].includes(new Date(d + 'T12:00Z').getUTCDay());
const back = (n, from = DAY) => new Date(Date.parse(from + 'T12:00Z') - n * 864e5).toISOString().slice(0, 10);
/** The n quiet (or busy) days before the day. */
const past = (n, busy = false) => { const out = []; for (let i = 1; out.length < n; i++) if (isBusy(back(i)) === busy) out.push(back(i)); return out };
/** Readings every 15 minutes, 5am to noon, from a number or a function of the time. */
const morning = v => Object.fromEntries(Array.from({length: 29}, (_, i) => 300 + i * 15).map(m => [m, typeof v === 'function' ? v(m) : v]));
const both = v => ({[W]: morning(v), [S]: morning(v)});
const times = (days, f) => Object.fromEntries(days.map((d, i) => [d, both(typeof f === 'function' ? f(i, d) : f)]));
const sky = (snow, more = {}) => ({at: 'x', advisory: null, blocks: Array.from({length: 8}, (_, i) => ({from: i * 180, to: i * 180 + 180, snow, temp: 20, gust: 5, vis: 10, ...more}))});
const skies = (days, snow) => Object.fromEntries(days.map(d => [d, {210: sky(snow)}]));
const dry = skies([DAY, ...past(40), ...past(20, true)], 0);
const plan = (over = {}) => P.plan({data: {times: {}, weather: dry}, day: DAY, canyon: '210', dest: 'Alta', arrive: 540, access: {W: 10, S: 10}, free: {W: 18, S: 18}, isBusy, live: null, nowMin: null, ...over});
const one = over => plan(over).options[0];

test('loads in a browser as a global, with no module system', () => {
  const box = vm.createContext({});
  vm.runInContext(readFileSync(new URL('../planner.js', import.meta.url), 'utf8'), box);
  assert.equal(typeof box.Planner.plan, 'function');
});

test('no history: a starter plan with a cushion, in the agreed shape', () => {
  const r = plan(), o = r.options[0];
  assert.deepEqual(Object.keys(r).sort(), ['best', 'options', 'tossup', 'weather']);
  assert.deepEqual(Object.keys(r.weather).sort(), ['advisory', 'at', 'gust', 'kind', 'overnight', 'snow', 'temp', 'vis']);
  assert.deepEqual(Object.keys(o).sort(), ['basis', 'closedDays', 'closedNow', 'drive', 'driveSlow', 'k', 'late', 'latest', 'leave', 'n', 'reachStart', 'snowAdd']);
  assert.deepEqual(r.options.map(x => x.k), ['W', 'S']);
  assert.deepEqual([o.basis, o.n, o.closedDays, o.late, o.closedNow, o.snowAdd], ['starter', 0, 0, false, false, 0]);
  assert.ok(o.drive >= 18 && o.driveSlow > o.drive);
  assert.equal(o.leave % 5, 0);
  assert.ok(o.leave < o.latest && o.leave + 10 <= o.reachStart && o.reachStart + o.driveSlow <= 540);
  for (const data of [{}, {times: {}, weather: {}, snow: {}}]) assert.equal(plan({data}).weather.kind, 'unknown');
});

test('busy days start slower than quiet ones', () => {
  assert.ok(one({day: back(4)}).drive > one().drive);
});

test('free flow missing: uses the lowest saved time, or leaves the approach out', () => {
  assert.deepEqual(plan({free: {W: null, S: 18}}).options.map(o => o.k), ['S']);
  assert.deepEqual(plan({free: {W: null, S: null}}), {...plan(), best: null, tossup: false, options: []});
  const data = {weather: dry, times: times(past(1), m => 16)};
  assert.equal(plan({data, free: {W: null, S: 18}}).options.length, 2);
  // A reading from the day itself doesn't count.
  assert.equal(plan({data: {weather: dry, times: times([DAY], 16)}, free: {W: null, S: 18}}).options.length, 1);
});

test('access missing: still gives the drive and when to reach the start, but no pick', () => {
  const r = plan({access: {W: null, S: 10}}), [w, s] = r.options;
  assert.deepEqual([w.leave, w.latest, w.late, r.best, r.tossup], [null, null, false, null, false]);
  assert.ok(w.drive > 0 && w.reachStart > 400 && s.leave > 0);
});

test('picks the approach you can leave later for, and calls near ties', () => {
  assert.equal(plan({access: {W: 10, S: 20}}).best, 'W');
  assert.equal(plan({access: {W: 20, S: 10}}).best, 'S');
  assert.equal(plan({access: {W: 10, S: 20}}).tossup, false);
  assert.equal(plan({access: {W: 10, S: 11}}).tossup, true);
  assert.equal(plan({access: {W: 10, S: 12}}).tossup, false); // 2 minutes, even if both round to the same 5
});

test('saved days take over gradually, by days not readings', () => {
  const at = n => one({data: {weather: dry, times: times(past(n), 50)}});
  const runs = [0, 1, 3, 7, 8, 30].map(at);
  assert.deepEqual(runs.map(o => o.basis), ['starter', 'mixed', 'mixed', 'mixed', 'saved', 'saved']);
  assert.deepEqual(runs.map(o => o.n), [0, 1, 3, 7, 8, 30]);
  for (let i = 1; i < runs.length; i++) assert.ok(runs[i].drive > runs[i - 1].drive);
  assert.ok(runs.at(-1).drive >= 46 && runs.at(-1).drive <= 50);
});

test('only earlier days of the same kind, with readings near the time, count', () => {
  const base = one(), with_ = t => one({data: {weather: dry, times: t}});
  assert.deepEqual(with_(times([DAY, '2027-03-11', '2027-03-12'], 90)), base);
  assert.deepEqual(with_(times(past(5, true), 90)), base);
  const early = Object.fromEntries(past(5).map(d => [d, {[W]: {300: 90, 315: 90}}]));
  assert.deepEqual(with_(early), base);
});

test('closures are counted but never averaged', () => {
  const days = past(10), open = times(days, 30), shut = structuredClone(open);
  for (const d of days.slice(0, 3)) for (const m in shut[d][W]) shut[d][W][m] = -1;
  const a = one({data: {weather: dry, times: open}}), b = one({data: {weather: dry, times: shut}});
  assert.deepEqual([a.closedDays, b.closedDays, a.n, b.n], [0, 3, 10, 7]);
  assert.ok(b.drive > 18 && Math.abs(a.drive - b.drive) <= 3);
  // Shut at the moment you'd set off: the open readings either side don't stand in for it.
  const gap = times(days, () => m => m >= 480 && m <= 510 ? -1 : 30);
  const g = one({data: {weather: dry, times: gap}, arrive: 530});
  assert.deepEqual([g.n, g.closedDays], [0, 10]);
});

test('rising congestion: uses the traffic when you set off, not when you arrive', () => {
  const at = m => m <= 420 ? 20 : Math.min(60, 20 + (m - 420) / 3);
  const o = one({data: {weather: dry, times: times(past(40), () => at)}, arrive: 540}), s = o.latest + 10;
  assert.ok(Math.abs(o.drive - at(s)) <= 3, `${o.drive} against ${at(s)}`);
  assert.ok(o.drive < at(540) - 5);
  assert.ok(s + o.drive <= 540 && s + o.drive >= 538);
});

test('falling congestion: waits for the queue to clear when that still gets you there', () => {
  const at = m => m < 480 ? 70 : m >= 510 ? 20 : 70 - (m - 480) * 5 / 3;
  const data = {weather: dry, times: times(past(40), () => at)};
  const o = one({data, arrive: 545});
  assert.ok(o.latest + 10 >= 505 && o.drive < 35);
  assert.ok(one({data, arrive: 500}).latest + 10 < 450);
});

test('a later arrival never means leaving earlier', () => {
  const data = {weather: dry, times: times(past(12), i => m => 20 + i + 20 * Math.exp(-(((m - 510) / 40) ** 2)))};
  let last = -Infinity;
  for (let arrive = 360; arrive <= 720; arrive += 5) { const o = one({data, arrive}); assert.ok(o.latest >= last); last = o.latest }
});

test('leaving before midnight comes out below zero', () => {
  const o = one({arrive: 20, access: {W: 30, S: 30}});
  assert.ok(o.leave < 0 && o.leave % 5 === 0 && o.latest < 0 && o.leave <= o.latest);
});

test('snow adds time and cushion, and more snow adds more', () => {
  const [none, some, lots] = [0, .4, 2].map(x => plan({data: {times: {}, weather: {[DAY]: {210: sky(x)}}}}));
  assert.deepEqual([none, some, lots].map(r => r.weather.kind), ['dry', 'snow', 'heavy']);
  const [a, b, c] = [none, some, lots].map(r => r.options[0]);
  assert.ok(a.reachStart > b.reachStart && b.reachStart > c.reachStart && a.leave > c.leave);
  assert.ok(a.snowAdd === 0 && b.snowAdd > 0 && c.snowAdd > b.snowAdd);
  assert.ok(c.driveSlow - c.drive > a.driveSlow - a.drive);
});

test('snow costs more when traffic is heavy', () => {
  const weather = {[DAY]: {210: sky(1)}}, add = arrive => one({data: {times: {}, weather}, arrive}).snowAdd;
  assert.ok(add(540) > add(780));
});

test('weather with missing parts never breaks the sums', () => {
  const nul = {snow: null, temp: null, gust: null, vis: null};
  for (const w of [null, {}, {blocks: null}, {blocks: []}, {blocks: [null]}, sky(null, nul), {at: null, blocks: [{}], advisory: null}]) {
    const r = plan({data: {times: {}, weather: {[DAY]: {210: w}}}});
    assert.equal(r.weather.kind, 'unknown');
    for (const v of Object.values(r.options[0])) assert.ok(typeof v !== 'number' || Number.isFinite(v));
  }
  assert.ok(one({data: {}}).driveSlow > one().driveSlow, 'no forecast gets more cushion');
});

test('older snow forecasts stand in, and supply the overnight snow', () => {
  const snow = {[DAY]: {210: {night: 5, day: 4, split: 300, at: 'then'}}};
  const old = plan({data: {snow}}).weather;
  assert.deepEqual([old.kind, old.overnight, old.snow, old.at, old.temp], ['heavy', 5, 1, 'then', null]);
  const mixed = plan({data: {snow, weather: {[DAY]: {210: {...sky(0), advisory: 'Winter Storm Warning'}}}}}).weather;
  assert.deepEqual([mixed.overnight, mixed.snow, mixed.at, mixed.temp, mixed.advisory], [5, 0, 'x', 20, 'Winter Storm Warning']);
});

test('snow on saved days is not counted twice', () => {
  const days = past(5);
  const snowy = {...skies(days, .6), [DAY]: {210: sky(.6)}};
  const o = one({data: {times: times(days, 45), weather: snowy}, arrive: 660}), none = one({data: {times: {}, weather: snowy}, arrive: 660});
  assert.ok(o.drive <= Math.max(45, none.drive));
  // The same readings mean a quicker road once the snow is taken off.
  const clear = one({data: {times: times(days, 45), weather: {...snowy, ...skies([DAY], 0)}}, arrive: 660});
  assert.ok(clear.drive < o.drive);
});

test('enough days of similar weather are used on their own', () => {
  const days = past(20), wet = days.slice(0, 8);
  const data = {times: times(days, i => i < 8 ? 60 : 20), weather: {...dry, ...skies(wet, .4)}};
  assert.deepEqual([one({data}).n, one({data: {...data, weather: {...data.weather, ...skies([DAY], .4)}}}).n], [12, 8]);
});

test('the cushion grows with how much saved days vary', () => {
  const cushion = f => { const o = one({data: {weather: dry, times: times(past(20), f)}}); return o.driveSlow - o.drive };
  assert.ok(cushion(i => 30 + i % 5 * 8) > cushion(i => 30 + i % 5 * 2) + 5);
  assert.ok(cushion(30) > 0);
});

test('live traffic pulls the plan, fading to nothing by 90 minutes', () => {
  const shift = now => one({live: {W: 60, S: 60}, nowMin: now}).drive - one().drive;
  const s = one().latest + 10;
  const far = shift(s - 150), mid = shift(s - 75), near = shift(s - 45);
  assert.equal(far, 0);
  assert.ok(mid > 0 && near > mid, `${far} ${mid} ${near}`);
  assert.ok(one({live: {W: null, S: null}, nowMin: 480}).drive === one().drive);
});

test('late only once the recommended time has passed', () => {
  const {leave} = one(), late = nowMin => one({nowMin}).late;
  assert.deepEqual([late(null), late(leave), late(leave + 1)], [false, false, true]);
});

test('closed now: picks the open approach even if it is slower or the other has no access time', () => {
  const r = plan({live: {W: -1, S: 20}, nowMin: 400, access: {W: 5, S: 30}});
  assert.deepEqual([r.options[0].closedNow, r.options[1].closedNow, r.best, r.tossup], [true, false, 'S', false]);
  assert.equal(plan({live: {W: -1, S: 20}, nowMin: 400, access: {W: null, S: 30}}).best, 'S');
  assert.equal(plan({live: {W: -1, S: -1}, nowMin: 400, access: {W: 5, S: 30}}).best, 'W');
  assert.ok(r.options[0].drive > 0);
});

const score = (t, more = {}) => P.accuracy({data: {times: t, weather: dry}, canyon: '210', dest: 'Alta', free: {W: 18, S: 18}, isBusy, ...more});
test('accuracy: null until a day can be predicted from an earlier one', () => {
  assert.equal(score({}), null);
  assert.equal(P.accuracy({data: {}, canyon: '210', dest: 'Alta', free: {}, isBusy}), null);
  assert.equal(score(times(past(1), 30)), null);
  assert.equal(score({...times(past(1), 30), ...times(past(1, true), 30)}), null);
  assert.equal(score(times(past(2), 30)).days, 1);
  assert.equal(score(times(past(3), -1)), null);
});

test('accuracy: looks only backward, and improves on steady days', () => {
  const days = past(20).sort(), steady = times(days, 40), a = score(steady), b = score(times(days.slice(0, 3), 40));
  assert.ok(a.typical < b.typical && a.worst >= a.typical);
  // A wild last day is scored against the days before it, and changes nothing about them.
  const wild = score({...steady, [days.at(-1)]: both(100)});
  assert.equal(wild.days, a.days);
  assert.ok(Math.abs(wild.typical - a.typical) <= 1); // the median can move one place, no more
  assert.ok(wild.worst > 50);
});

test('works on the real saved data', () => {
  const data = JSON.parse(readFileSync(new URL('../data/data.json', import.meta.url)));
  for (const [canyon, dest] of [['210', 'Alta'], ['210', 'Snowbird Entry 1'], ['190', 'Brighton'], ['190', 'Silver Fork']]) {
    const day = Object.keys(data.days).sort().at(-1), r = P.plan({data, day: back(-1, day), canyon, dest, arrive: 540, access: {W: 10, S: 12}, free: {W: null, S: null}, isBusy: () => true, live: null, nowMin: null});
    assert.equal(r.options.length, 2);
    for (const o of r.options) assert.ok(o.drive > 5 && o.leave < o.latest && o.latest < 540);
  }
});
