const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {runInNewContext} = require('node:vm');

test('collapsing the sidebar closes Waiting and expanding does not reopen it', () => {
  let click, collapsed;
  const waiting = {open: false, addEventListener() {}};
  const elements = {
    'waiting-navigation': waiting,
    'sidebar-toggle': {setAttribute() {}, addEventListener: (_, fn) => { click = fn; }},
    'portal-sidebar': {removeAttribute() {}},
    'portal-shell': {classList: {toggle: (_, value) => { collapsed = value; }, contains: () => collapsed, add() {}}},
  };
  runInNewContext(readFileSync(join(__dirname, '../../static/sidebar.js'), 'utf8'), {
    document: {getElementById: id => elements[id]},
    localStorage: {getItem: key => key === 'support-waiting-open' ? 'true' : 'false', setItem() {}},
    matchMedia: () => ({matches: false, addEventListener() {}}), requestAnimationFrame: fn => fn(),
  });
  assert.equal(waiting.open, true);
  click();
  assert.equal(collapsed, true);
  assert.equal(waiting.open, false);
  click();
  assert.equal(collapsed, false);
  assert.equal(waiting.open, false);
});
