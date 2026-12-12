import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { Script } from 'node:vm';
import worker from '../dist/server/index.js';

async function serve(path, owner = false) {
  const headers = owner ? {
    'oai-authenticated-user-id': 'owner',
    'oai-authenticated-user-email': 'owner@example.com',
  } : {};
  const response = await worker.fetch(new Request('https://studio.test' + path, { headers }), {
    MOA_ADMIN_EMAIL: 'owner@example.com',
  });
  assert.equal(response.status, 200);
  return response.text();
}

test('deployed scripts are valid JavaScript and retain literal dollar signs', async () => {
  for (const [path, name] of [['/viewer.js', 'viewer'], ['/admin/app.js', 'admin']]) {
    const script = await serve(path, name === 'admin');
    new Script(script, { filename: path });
    assert.equal(script, await readFile(new URL('../src/pages/' + name + '.js', import.meta.url), 'utf8'));
  }
});

async function viewer() {
  const html = await serve('/');
  const nodes = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(([, id]) => ['#' + id, new EventTarget()]));
  const buttons = [...html.matchAll(/<button [^>]*data-play/g)].map(() => new EventTarget());
  assert.equal(buttons.length, 2);
  const dialog = nodes.get('#player-dialog');
  const player = nodes.get('#player');
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.dispatchEvent(new Event('close')); };
  const document = {
    querySelector: selector => nodes.get(selector),
    querySelectorAll: selector => selector === '[data-play]' ? buttons : [],
  };
  new Script(await serve('/viewer.js')).runInNewContext({ document });
  return { buttons, dialog, player, close: nodes.get('#close-player'), message: nodes.get('#player-message') };
}

test('both viewer buttons open and start playback on click, closing pauses', async () => {
  const { buttons, player, dialog, close } = await viewer();
  const events = [];
  player.play = () => { events.push('play'); };
  player.pause = () => { events.push('pause'); };
  for (const button of buttons) {
    button.dispatchEvent(new Event('click'));
    assert.ok(dialog.open);
    close.dispatchEvent(new Event('click'));
    assert.ok(!dialog.open);
  }
  assert.deepEqual(events, ['play', 'pause', 'play', 'pause']);
});

test('a blocked start gives guidance in the dialog until playback begins', async () => {
  const { buttons, player, message } = await viewer();
  player.play = async () => { throw new DOMException('blocked', 'NotAllowedError'); };
  buttons[0].dispatchEvent(new Event('click'));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(message.hidden, false);
  assert.match(message.textContent, /▶/);
  player.dispatchEvent(new Event('playing'));
  assert.equal(message.hidden, true);
});
