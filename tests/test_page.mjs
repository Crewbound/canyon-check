// Runs the page's own script with a stand-in for the browser. Needs only Node: node --test tests/test_page.mjs
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];
const plannerFile = new URL('../planner.js', import.meta.url);
const real = existsSync(plannerFile) && new Function(readFileSync(plannerFile, 'utf8') + '\n;return typeof Planner === "undefined" ? globalThis.Planner : Planner')();
const at = (day, time) => Date.parse(`${day}T${time}:00-07:00`);
const text = h => h.replace(/<svg[\s\S]*?<\/svg>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

/** Open the page at a Utah time with the given data; returns the visible text and raw HTML. */
async function page({now = at('2027-01-01', '09:00'), cars = 1500, age = 10, rows, saved = {}, canyon = '210', mode = 'now', mins = ['10', '12'], mem: kept = {}, planner = stub(), pick = {}}) {
  const els = {}, button = v => ({dataset: {v}, attrs: {}, textContent: '', setAttribute(k, x) { this.attrs[k] = x }});
  const kids = {canyon: ['210', '190'], mode: ['now', 'next'], when: ['0', '1'], dest: ['0', '1']};
  const el = i => ({children: (kids[i] || []).map(button), setAttribute() {}, style: {}, focus() {},
    querySelector() { const m = /class="big"[^>]*>([^<]*)/.exec(this.innerHTML); return m && {textContent: m[1]} }});
  const document = {getElementById: i => els[i] ??= el(i), querySelectorAll: () => [], addEventListener() {}, hidden: false};
  const mem = {canyon, ...(mins && {a6: mins[0], a9: mins[1]}), ...kept};
  const localStorage = {getItem: k => mem[k] ?? null, setItem(k, v) { mem[k] = v }};
  class Clock extends Date { constructor(...a) { super(...(a.length ? a : [now])) } static now() { return now } }
  const click = (id, v) => els[id].onclick({target: {dataset: {v}}}), type = v => els.arr.oninput({target: {value: v}});
  const counts = cars == null ? [] : [0, 30, 60].map(m => ({FREEWAY_ID: canyon, TIME_ID: now - (age + m) * 6e4, NET_VOLUME_ON_ROUTE: cars}));
  const fetch = async u => {
    if (u.includes('data.json')) return {ok: true, json: async () => ({days: {}, times: {}, posts: [], fulls: [], marks: {}, ok: {counts: new Date(now), posts: new Date(now)}, ...saved})};
    const f = u.includes('CC_Volume') ? counts : rows ?? times(now, {});
    return {ok: true, json: async () => ({features: f.map(attributes => ({attributes}))})};
  };
  const run = new Function('document', 'localStorage', 'fetch', 'Date', 'location', 'setInterval', 'mode0', 'Planner', `${script};mode=mode0;return load()`);
  await run(document, localStorage, fetch, Clock, {hostname: 'localhost', pathname: '/'}, () => {}, mode, planner);
  if (pick.day) click('when', pick.day === 'tomorrow' ? '1' : '0');
  if (pick.dest) click('dest', pick.dest);
  if (pick.arrive != null) type(pick.arrive);
  const out = text(els.out.innerHTML);
  assert.doesNotMatch(out, /undefined|NaN|null|Infinity/);
  const on = id => els[id].children.findIndex(b => b.attrs['aria-pressed']);
  return {out, raw: els.out.innerHTML, els, mem, click, type, on, top: out.split(' Parking ')[0], now: () => text(els.out.innerHTML), tick: ms => { now = ms }};
}
function times(ms, over) {
  const o = [];
  for (const [d, t] of [['Alta', 20], ['Snowbird Entry 1', 16], ['Brighton', 21], ['Silver Fork', 17]])
    for (const k of ['6200 S', '9000 S']) o.push({Label: `${k} to ${d}`, Current_Travel_Time__min_: over[`${k} to ${d}`] ?? over[d] ?? t, Free_Flow_Travel_Time__min_: t, LATEST_LOCAL_DATETIME: ms, ...(over.null === k && {Current_Travel_Time__min_: null})});
  return o;
}
/** A stand-in planner: 30 min of canyon from each start, 35 to be safe. Records what the page asked for. */
function stub(over = {}, acc = null) {
  const asked = [];
  return {asked, accuracy: () => acc, plan(q) {
    asked.push(q);
    const {W, S, ...rest} = over, options = ['W', 'S'].map(k => {
      const a = q.access[k], start = q.arrive - 35;
      const leave = a == null ? null : start - a;
      return {k, leave, latest: a == null ? null : q.arrive - 30 - a, reachStart: start, drive: 30, driveSlow: 35, snowAdd: 0, basis: 'saved', n: 6, closedDays: 0, late: q.nowMin != null && leave != null && leave < q.nowMin, closedNow: q.live?.[k] < 0, ...over[k]};
    });
    return {weather: {kind: 'dry', snow: 0, overnight: 0, temp: 30, gust: 5, vis: 10, advisory: null, at: null}, best: q.access.W == null || q.access.S == null ? null : 'W', tossup: false, options, ...rest};
  }};
}
const NOW = at('2027-01-01', '09:00');
const pred = {made: '2027-01-01T20:00-07:00', n: 2, alike: true, mark: 3700, learned: false, half: 510, fills: 690, peak: 3900, peakAt: 735, curve: [[300, 0], [690, 3700], [735, 3900], [1080, 500]]};
const snow = {night: 4.2, day: 0.5, split: 300, at: '2027-01-01T08:50-07:00'};
const next = (p, more = {}) => page({mode: 'next', pick: {day: 'tomorrow'}, saved: {log: {'2027-01-02': {210: {...pred, ...p}}}, snow: {'2027-01-02': {210: snow}}, ...more}});

test('a missing drive time is not zero minutes', async () => {
  const {out} = await page({rows: times(NOW, {null: '6200 S'})});
  assert.match(out, /Drive time right now 9400 South/);
  assert.doesNotMatch(out, /I-215|faster than/);
  assert.match(out, /no time for the other approach/);
});
test('one approach closed and the other missing is not a closed road', async () => {
  const rows = times(NOW, {null: '9000 S', Alta: -1, 'Snowbird Entry 1': -1});
  const {out} = await page({rows});
  assert.match(out, /I-215 to Wasatch Blvd is closed UDOT has no time for the other approach/);
  assert.doesNotMatch(out, /road closed/i);
});
test('closed road: lots say so, and old closures are labelled old', async () => {
  let {out} = await page({cars: 5, rows: times(NOW, {Alta: -1, 'Snowbird Entry 1': -1})});
  assert.match(out, /UDOT shows the road closed/);
  assert.match(out, /Alta Road closed/);
  assert.doesNotMatch(out, /Plenty of room/);
  ({out} = await page({rows: times(NOW - 20 * 36e5, {Alta: -1, 'Snowbird Entry 1': -1})}));
  assert.match(out, /Old drive times: 20 hours old/);
  assert.doesNotMatch(out, /Alta Road closed/);
});
test('road open only as far as the lower resort', async () => {
  const {out, raw} = await page({rows: times(NOW, {Alta: -1})});
  assert.match(out, /Road closed to Alta, open to Snowbird/);
  assert.match(out, /min to Snowbird/);
  assert.match(raw, /destination=Snowbird/);
});
test('Alta’s own status beats the estimate only when set today and checked recently', async () => {
  const alta = (t, changed = '2027-01-01T08:40-07:00', t0 = '2027-01-01T08:52-07:00') => ({alta: {text: t, more: '', t: t0, changed}});
  for (const s of ['Available', 'Lots Full', 'Almost Full', 'Limited', 'Closed'])
    assert.match((await page({saved: alta(s)})).out, new RegExp(`Alta Alta says: ${s}`), s);
  for (const a of [alta('Reservation Req'), alta('Lots Full', '2026-12-31T08:40-07:00'), alta('Available', undefined, '2027-01-01T06:00-07:00'), {alta: {text: 'Available', t: '2027-01-01T08:52-07:00'}}])
    assert.match((await page({saved: a})).out, /Alta Plenty of room/);
  const full = m => ({fulls: [{day: '2027-01-01', resort: 'Alta', min: m}]});
  assert.match((await page({saved: {...alta('Available'), ...full(500)}})).out, /Alta says: Available/);
  assert.match((await page({saved: {...alta('Available'), ...full(530)}})).out, /Alta Reported full at 8:50am/);
  assert.doesNotMatch((await page({saved: alta('Available <img src=x>')})).raw, /<img src=x>/);
});
test('old counts lose the green label', async () => {
  let {out} = await page({age: 90});
  assert.match(out, /Alta Counts are old/);
  assert.match(out, /probably changed since/);
  ({out} = await page({age: 300}));
  assert.match(out, /no current estimate/);
  assert.doesNotMatch(out, /Plenty of room|% full/);
  ({out} = await page({cars: null}));
  assert.match(out, /Couldn’t get UDOT car counts/);
});
test('overnight counts below zero show as zero', async () => {
  assert.match((await page({cars: -162})).out, /about 0% full.* 0 cars in Little/);
});
test('no winner without the person’s own minutes', async () => {
  const {out} = await page({mins: null});
  assert.match(out, /Add your minutes/);
  assert.doesNotMatch(out, /Take |faster than/);
});
test('tomorrow: fill time, peak, easy day, and the guess label', async () => {
  let {out} = await next({});
  assert.match(out, /Be up there by 8:30am.*Expect them to fill around 11:30am/);
  assert.match(out, /From 2 weekend or holiday days so far\. The full mark is still a starter guess/);
  ({out} = await next({fills: null, peak: 3400}));
  assert.match(out, /could get close to full, around 12:15pm/);
  ({out} = await next({half: null, fills: null, peak: 900, learned: true}));
  assert.match(out, /Should be an easy day.*about 24% full/);
  assert.doesNotMatch(out, /starter guess/);
});
test('tomorrow: snow wording and missing pieces', async () => {
  let {out} = await next({});
  assert.match(out, /about 4 inches overnight \(5pm to 5am\), under 1 inch from 5am to 5pm\. Snow days can fill earlier, so go earlier than this/);
  ({out} = await next({}, {snow: {'2027-01-02': {210: {...snow, night: 0, day: 0}}}}));
  assert.match(out, /Snow forecast: none\./);
  ({out} = await next({}, {snow: {'2027-01-02': {210: {...snow, at: '2026-12-31T08:50-07:00'}}}}));
  assert.match(out, /24 hours old/);
  ({out} = await page({mode: 'next'}));
  assert.match(out, /No parking prediction has been saved.*No snow forecast saved/);
});
test('accuracy line', async () => {
  const acc = async a => (await next({}, {accuracy: {210: a}})).out;
  assert.doesNotMatch(await acc({days: 4, timed: 4, typical: 5, worst: 5, wrong: 0}), /days checked/);
  assert.match(await acc({days: 10, timed: 1, typical: 5, worst: 5, wrong: 2}), /Last 10 days checked: on the 1 day lots passed half full as predicted, the time was typically off by 5 min, 5 at worst; 2 days got it wrong/);
  assert.match(await acc({days: 7, timed: 0, typical: null, worst: null, wrong: 0}), /right every time/);
});
const trip = (planner, more = {}) => page({mode: 'next', now: at('2027-01-01', '06:00'), planner: planner || stub(), ...more});
const W = 'I-215 to Wasatch Blvd';
test('plan: leave time, approach, no-cushion time, comparison and directions', async () => {
  const {top, raw, els, out} = await trip();
  assert.match(top, new RegExp(`Leave home by 8:15am Take ${W} to be at Alta by 9:00am\\. With no cushion, 8:20am is the latest`));
  assert.match(top, /30 to 35 min from 6200 S, be there by 8:25am Leave 8:15am 9400 South 30 to 35 min from 9000 S, be there by 8:25am Leave 8:13am/);
  assert.match(top, /Based on 6 similar mornings/);
  assert.match(top, /avalanche work or crashes can’t be predicted/);
  assert.match(raw, /destination=Alta/);
  assert.doesNotMatch(out, /Usually faster/);
  assert.equal(els.say.textContent, 'Leave home by 8:15am');
  assert.equal(els.plan.hidden, false);
  assert.equal((await page({})).els.plan.hidden, true);
});
test('plan: what the page asks the planner', async () => {
  let q;
  const ask = async (o = {}) => { const p = stub(); await trip(p, o); return p.asked.at(-1) };
  q = await ask({rows: times(at('2027-01-01', '05:50'), {Alta: 25})});
  assert.deepEqual([q.day, q.canyon, q.dest, q.arrive, q.access, q.free, q.live, q.nowMin], ['2027-01-01', '210', 'Alta', 540, {W: 10, S: 12}, {W: 20, S: 20}, {W: 25, S: 25}, 360]);
  assert.equal(q.isBusy('2027-01-01'), true);
  q = await ask({rows: times(at('2027-01-01', '05:10'), {})});
  assert.deepEqual(q.live, {W: null, S: null}, 'drive times 50 min old are not live');
  q = await ask({pick: {day: 'tomorrow'}});
  assert.deepEqual([q.day, q.live, q.nowMin], ['2027-01-02', null, null]);
});
test('plan: day default, choices kept, resort follows the canyon', async () => {
  assert.equal((await trip(null, {now: at('2027-01-01', '10:59'), mem: {arrive: '12:00'}})).on('when'), 0);
  assert.equal((await trip(null, {now: at('2027-01-01', '11:00')})).on('when'), 1);
  const p = await trip(null, {pick: {dest: '1', arrive: '08:15'}});
  assert.match(p.top, /at Snowbird by 8:15am/);
  assert.deepEqual([p.mem.to210, p.mem.arrive], ['Snowbird', '08:15']);
  p.click('canyon', '190');
  assert.deepEqual(p.els.dest.children.map(b => b.textContent), ['Brighton', 'Solitude']);
  assert.match(p.now(), /at Brighton by 8:15am/);
  p.click('canyon', '210');
  assert.match(p.now(), /at Snowbird by 8:15am/);
  const again = await trip(null, {mem: p.mem});
  assert.match(again.top, /at Snowbird by 8:15am/);
  assert.equal(again.els.arr.value, '08:15');
});
test('plan: a chosen day does not slide at 11am or at midnight', async () => {
  const p = await trip(null, {now: at('2027-01-01', '10:55'), pick: {arrive: '13:00'}});
  p.tick(at('2027-01-01', '11:05')); p.type('13:15');
  assert.equal(p.on('when'), 0);
  p.click('when', '1'); p.tick(at('2027-01-02', '06:00')); p.type('09:00');
  assert.equal(p.on('when'), 0, 'yesterday’s tomorrow is today');
});
test('plan: blank, odd and passed times', async () => {
  const p = await trip(null, {pick: {arrive: ''}});
  assert.match(p.top, /Pick an arrival time/);
  assert.equal(p.mem.arrive, undefined);
  assert.equal(p.els.arr.value, '09:00', 'the page never rewrites the field');
  p.type('09:07');
  assert.match(p.now(), /at Alta by 9:07am/);
  for (const bad of ['banana', '25:00', '']) assert.match((await trip(null, {mem: {arrive: bad}})).top, /by 9:00am/);
  assert.match((await trip(null, {now: at('2027-01-01', '09:00')})).top, /9:00am has already passed today/);
  assert.match((await trip(null, {pick: {arrive: '00:20', day: 'tomorrow'}})).top, /Leave home by 11:35pm the evening before/);
});
test('plan: late', async () => {
  const late = (h, m) => trip(null, {now: at('2027-01-01', h), ...m});
  assert.match((await late('08:18')).top, /Leave now .*safe time to leave was 8:15am.*8:20am is the latest/);
  assert.match((await late('08:30')).top, /You’ll probably be late .*gets you to Alta around 9:10am, not 9:00am/);
});
test('plan: access minutes missing', async () => {
  let {top, raw} = await trip(null, {mins: null});
  assert.match(top, /Add your drive to get a leave time.*30 to 35 min from 6200 S 6200 S by 8:25am/);
  assert.doesNotMatch(top, /Leave home|Take /);
  assert.doesNotMatch(raw, /google\.com\/maps/);
  ({top} = await trip(null, {mins: ['10', '']}));
  assert.match(top, /Leave home by 8:15am That’s by I-215.*Add your minutes to both starting points/);
});
test('plan: closures, toss-up and nothing to go on', async () => {
  let {top} = await trip(null, {rows: times(at('2027-01-01', '06:00'), {'6200 S to Alta': -1})});
  assert.match(top, /Take 9400 South.*Closed right now/);
  ({top} = await trip(null, {rows: times(at('2027-01-01', '06:00'), {Alta: -1})}));
  assert.match(top, /both approaches closed right now\. The plan below only works if the road reopens/);
  ({top} = await trip(stub({tossup: true})));
  assert.match(top, /Leave home by 8:13am Either approach works, it’s a toss-up to be at Alta by 9:00am\. With no cushion, 8:18am/);
  ({top} = await trip(stub({options: [], best: null})));
  assert.match(top, /No drive times to plan with/);
  ({top} = await trip({plan() { throw Error('expected by this test') }}));
  assert.match(top, /trip planner didn’t load/);
  ({top} = await trip(stub({S: {closedDays: 2}})));
  assert.match(top, /Closed for part of 2 saved mornings/);
});
test('plan: weather, basis and accuracy', async () => {
  const w = {kind: 'snow', snow: 1.6, overnight: 4, temp: 18.4, gust: 41, vis: .5, advisory: '<img src=x> Advisory', at: null};
  let {top, raw} = await trip(stub({weather: w, W: {snowAdd: 7.6, basis: 'starter', n: 0}}));
  assert.match(top, /about 4 inches overnight, about 2 inches around your drive\. Snow adds about 8 min/);
  assert.match(top, /18°F, gusts to 41 mph, visibility under a mile/);
  assert.match(top, /This is a starter guess/);
  assert.doesNotMatch(top, /similar morning|checked against/);
  assert.doesNotMatch(raw, /<img src=x>/);
  assert.match((await trip(stub({weather: {...w, advisory: true}}))).top, /A winter weather alert covers this day/);
  ({top} = await trip(stub({weather: {kind: 'unknown', snow: null, overnight: null, temp: null, gust: null, vis: null, advisory: null, at: null}, W: {basis: 'mixed', n: 1}}, {days: 4, typical: 3, worst: 9})));
  assert.match(top, /No forecast for this trip, so only a few spare minutes/);
  assert.match(top, /Partly a starter guess: only 1 similar morning of/);
  assert.doesNotMatch(top, /checked against/);
  ({top} = await trip(stub({}, {days: 5, typical: 3.4, worst: 9})));
  assert.match(top, /checked against 5 saved days: typically off by 3 min, 9 at worst/);
});
test('plan: lots already filling, and today without a curve', async () => {
  const log = {log: {'2027-01-01': {210: {...pred, curve: undefined}}}}, go = (m, s = log) => trip(null, {saved: s, pick: {arrive: m}});
  assert.doesNotMatch((await go('08:00')).top, /Lots are predicted/);
  assert.match((await go('09:00')).top, /Lots are predicted to be half full by 8:30am/);
  assert.match((await go('12:00')).top, /Lots are predicted to be full by 11:30am/);
  assert.match((await go('12:00', {...log, fulls: [{day: '2027-01-01', resort: 'Alta', min: 350}]})).top, /Alta was reported full at 5:50am today/);
  const {out} = await trip(null, {now: at('2027-01-01', '10:00'), saved: log, pick: {arrive: '12:00'}});
  assert.match(out, /Lots were expected to pass half full by 8:30am Expect them to fill around 11:30am/);
});
test('controls live outside the redrawn part, with labels', () => {
  const body = html.slice(html.indexOf('<main>'), html.indexOf('</main>'));
  assert.match(body, /<label[^>]*>[^<]*<input id="arr" type="time" step="900"/);
  assert.ok(body.includes('<div id="out"></div>'));
  assert.ok(html.indexOf('src="planner.js"') < html.indexOf("'use strict'"));
});
test('the real planner works with the page', {skip: !real && 'planner.js is not there yet'}, async () => {
  const data = JSON.parse(readFileSync(new URL('../data/data.json', import.meta.url), 'utf8'));
  for (const canyon of ['210', '190']) for (const dest of ['0', '1']) for (const day of ['today', 'tomorrow']) for (const mins of [['10', '12'], null])
    for (const saved of [{}, data]) {
      const {top} = await trip(real, {canyon, mins, saved, pick: {dest, day}});
      assert.match(top, mins ? /Leave home by \d+:\d\d[ap]m (Take|Either)/ : /Add your drive to get a leave time/);
      assert.match(top, /starter guess|similar morning/);
    }
});
