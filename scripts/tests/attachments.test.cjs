const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {runInNewContext} = require('node:vm');
const {test} = require('node:test');

function uploadForm() {
  const listeners = {};
  const element = () => ({append() {}, setAttribute() {}, addEventListener() {}});
  const status = {};
  const form = {dataset: {}, parentElement: {matches: () => false},
    addEventListener: (name, listener, capture) => { listeners[name] = {listener, capture}; }};
  const input = {form, files: [], accept: '.png,.pdf',
    addEventListener: (_, listener) => { input.change = listener; },
    dispatchEvent: () => input.change(), setCustomValidity: value => { input.error = value; }};
  const picker = {dataset: {maxFiles: '2', maxFileMb: '1', maxBatchMb: '2'},
    closest: () => null, classList: {remove() {}},
    querySelector: selector => selector === 'input[type=file]' ? input :
      selector === 'ul' ? {replaceChildren() {}, append() {}} :
      selector === '.upload-status' ? status : {}};
  class DataTransfer {
    files = [];
    items = {add: file => this.files.push(file)};
  }
  runInNewContext(readFileSync(join(__dirname, '../../static/attachments.js'), 'utf8'), {
    document: {querySelectorAll: () => [picker], addEventListener() {},
      createElement: element, createTextNode: text => text}, DataTransfer, Event,
  });
  const paste = (files, inEditor = true) => {
    const event = {target: {closest: () => inEditor}, clipboardData: {files},
      preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; }};
    listeners.paste.listener(event);
    return event;
  };
  return {input, form, listeners, paste};
}

test('binary paste appends to attachments before the rich editor handles it', () => {
  const {input, listeners, paste} = uploadForm();
  const existing = {name: 'existing.pdf', size: 50}, image = {name: 'image.png', size: 100};
  input.files = [existing];
  const event = paste([image]);
  assert.equal(listeners.paste.capture, true);
  assert.equal(event.prevented && event.stopped, true);
  assert.deepEqual(Array.from(input.files), [existing, image]);
  assert.equal(input.error, '');
  paste([image]);
  assert.match(input.error, /Too many files/);
});

test('text and other fields are untouched; uploads cannot change mid-submit', () => {
  const {input, form, paste} = uploadForm();
  const image = {name: 'image.png', size: 100};
  assert.equal(paste([]).prevented, undefined);
  assert.equal(paste([image], false).prevented, undefined);
  form.dataset.uploading = 'true';
  paste([image]);
  assert.equal(input.files.length, 0);
});

test('pasted files retain extension and size validation', () => {
  const {input, paste} = uploadForm();
  paste([{name: 'blocked.exe', size: 100}]);
  assert.match(input.error, /file type is not allowed/);
  input.files = [];
  paste([{name: 'large.png', size: 1500000}]);
  assert.match(input.error, /per-file size limit/);
});
