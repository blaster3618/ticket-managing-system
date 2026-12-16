const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {runInNewContext} = require('node:vm');

function page(responseTimeout = '36000') {
  let now = 100000, callback, submissions = 0, requests = 0;
  const events = {}, values = new Map();
  const form = {submit() { submissions++; }};
  runInNewContext(readFileSync(join(__dirname, '../../static/session-idle.js'), 'utf8'), {
    document: {
      getElementById: () => ({dataset: {timeout: '36000', user: '1', activityUrl: '/activity/'}}),
      querySelector: () => ({form}), addEventListener: (name, fn) => { events[name] = fn; },
    },
    window: {addEventListener: (name, fn) => { events[name] = fn; }},
    localStorage: {getItem: key => values.get(key), setItem: (key, value) => values.set(key, value)},
    Date: {now: () => now}, clearTimeout() {}, setTimeout: fn => { callback = fn; },
    fetch: async () => { requests++; return {status: 204, headers: {get: () => responseTimeout}}; },
  });
  return {events, values, form, advance: ms => { now += ms; }, tick: () => callback(),
    get now() { return now; }, get submissions() { return submissions; }, get requests() { return requests; }};
}

test('unattended tab logs out at ten hours without renewal requests', () => {
  const p = page();
  p.advance(36000000 - 1); p.tick();
  assert.equal(p.submissions, 0);
  p.advance(1); p.tick();
  assert.equal(p.submissions, 1);
  assert.equal(p.requests, 0);
  assert.equal(p.form.target, '_top');
});

test('interaction renews; activity in another tab extends the idle deadline', () => {
  const p = page();
  p.advance(60000); p.events.keydown();
  assert.equal(p.requests, 1);
  p.advance(35900000);
  p.values.set('support-activity-1', String(p.now));
  p.events.storage({key: 'support-activity-1'});
  p.advance(100001); p.tick();
  assert.equal(p.submissions, 0);
});

test('returning from sleep cannot revive an idle tab', () => {
  const p = page();
  p.advance(36000001); p.events.pointerdown(); p.events.focus();
  assert.equal(p.submissions, 1);
  assert.equal(p.requests, 0);
});

test('activity response applies an updated administrator timeout', async () => {
  const p = page('7200');
  p.advance(60000); p.events.keydown();
  await Promise.resolve();
  p.advance(7200000); p.tick();
  assert.equal(p.submissions, 1);
});
