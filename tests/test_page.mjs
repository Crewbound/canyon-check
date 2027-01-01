// Runs the page's own script with a stand-in for the browser. Needs only Node: node --test tests/test_page.mjs
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];
const at = (day, time) => Date.parse(`${day}T${time}:00-07:00`);
const text = h => h.replace(/<svg[\s\S]*?<\/svg>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

/** Open the page at a Utah time with the given data; returns the visible text and raw HTML. */
async function page({now = at('2027-01-01', '09:00'), cars = 1500, age = 10, rows, saved = {}, canyon = '210', mode = 'now', mins = ['10', '12']}) {
  const els = {}, el = () => ({children: [], setAttribute() {}, style: {}});
  const document = {getElementById: i => els[i] ??= el(), querySelectorAll: () => [], addEventListener() {}, hidden: false};
  const mem = {canyon, ...(mins && {a6: mins[0], a9: mins[1]})};
  const localStorage = {getItem: k => mem[k] ?? null, setItem(k, v) { mem[k] = v }};
  class Clock extends Date { constructor(...a) { super(...(a.length ? a : [now])) } static now() { return now } }
  const counts = cars == null ? [] : [0, 30, 60].map(m => ({FREEWAY_ID: canyon, TIME_ID: now - (age + m) * 6e4, NET_VOLUME_ON_ROUTE: cars}));
  const fetch = async u => {
    if (u.includes('data.json')) return {ok: true, json: async () => ({days: {}, times: {}, posts: [], fulls: [], marks: {}, ok: {counts: new Date(now), posts: new Date(now)}, ...saved})};
    const f = u.includes('CC_Volume') ? counts : rows ?? times(now, {});
    return {ok: true, json: async () => ({features: f.map(attributes => ({attributes}))})};
  };
  const run = new Function('document', 'localStorage', 'fetch', 'Date', 'location', 'setInterval', 'mode0', `${script};mode=mode0;return load()`);
  await run(document, localStorage, fetch, Clock, {hostname: 'localhost', pathname: '/'}, () => {}, mode);
  const out = text(els.out.innerHTML);
  assert.doesNotMatch(out, /undefined|NaN|null|Infinity/);
  return {out, raw: els.out.innerHTML};
}
function times(ms, over) {
  const o = [];
  for (const [d, t] of [['Alta', 20], ['Snowbird Entry 1', 16], ['Brighton', 21], ['Silver Fork', 17]])
    for (const k of ['6200 S', '9000 S']) o.push({Label: `${k} to ${d}`, Current_Travel_Time__min_: over[`${k} to ${d}`] ?? over[d] ?? t, Free_Flow_Travel_Time__min_: t, LATEST_LOCAL_DATETIME: ms, ...(over.null === k && {Current_Travel_Time__min_: null})});
  return o;
}
const NOW = at('2027-01-01', '09:00');
const pred = {made: '2027-01-01T20:00-07:00', n: 2, alike: true, mark: 3700, learned: false, half: 510, fills: 690, peak: 3900, peakAt: 735, curve: [[300, 0], [690, 3700], [735, 3900], [1080, 500]]};
const snow = {night: 4.2, day: 0.5, split: 300, at: '2027-01-01T08:50-07:00'};
const next = (p, more = {}) => page({mode: 'next', saved: {log: {'2027-01-02': {210: {...pred, ...p}}}, snow: {'2027-01-02': {210: snow}}, ...more}});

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
  assert.match(out, /No prediction has been saved.*No snow forecast saved/);
});
test('accuracy line', async () => {
  const acc = async a => (await next({}, {accuracy: {210: a}})).out;
  assert.doesNotMatch(await acc({days: 4, timed: 4, typical: 5, worst: 5, wrong: 0}), /days checked/);
  assert.match(await acc({days: 10, timed: 1, typical: 5, worst: 5, wrong: 2}), /Last 10 days checked: on the 1 day lots passed half full as predicted, the time was typically off by 5 min, 5 at worst; 2 days got it wrong/);
  assert.match(await acc({days: 7, timed: 0, typical: null, worst: null, wrong: 0}), /right every time/);
});
test('usual mornings need three days and ignore one-sided closures', async () => {
  const day = (w, s) => ({'6200 S to Alta': {480: w, 495: w}, '9000 S to Alta': {480: s, 495: s}});
  const d = {'2026-12-28': day(20, 19), '2026-12-29': day(20, 19)};
  assert.match((await next({}, {times: d})).out, /after a few mornings/);
  const {out} = await next({}, {times: {...d, '2026-12-30': day(20, 19), '2026-12-31': day(50, -1)}});
  assert.match(out, /Usually faster, 7 to 10am \(3 mornings\)/);
  assert.match(out, /closed for part of 1 of 4 mornings 31 min to Alta/);
  assert.match(out, /30 min to Alta/);
});
