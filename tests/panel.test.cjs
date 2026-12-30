const assert = require('node:assert/strict');
const test = require('node:test');
const { open, read } = require('./page.cjs');

const AGENTS = { claude: 'Claude Code', codex: 'Codex' };
const CONTEXT = { sources: 'folder', agent: 'claude', model: '', workspace: '/work/api', session: '', vocabulary: '', language: 'en', reply: 'same', allow: [] };
const refuse = (error, status = 400) => { throw Object.assign(new Error(error), { status, error }); };
const question = (id, values) => ({ id, text: `Question ${id}?`, capturedAt: 1700000000 + id, status: 'answered', agent: 'claude', tokens: null,
  note: '', suggestion: { question: `Question ${id}?`, answer: `Answer ${id}.`, source: 'a.py:1', excerpt: 'x' }, ...values });

// A server with only what these tests touch: `calls` keeps every action and `down` cuts the connection.
function local({ contexts = [null], questions = [], agents = AGENTS } = {}) {
  const sessions = contexts.map((context, index) => ({ id: `s${index}`, name: `Session ${index + 1}`, context, questions: index ? [] : questions }));
  const server = { sessions, active: sessions[0], agents, listening: 'idle', generation: 0, calls: [], down: false };
  server.snapshot = () => ({
    state: server.listening, generation: server.generation, seconds: 0, input: 'microphone', message: '', lastText: '', system: 'macos', arch: 'arm64',
    stillThere: server.stillThere ?? null,
    session: server.active.id, context: server.active.context, questions: server.active.questions, agents: server.agents, web: ['claude', 'codex'],
    sessions: sessions.map(({ id, name, context, questions: asked }) => ({ id, name, questions: asked.length, tokens: null, agent: context?.agent || null, folder: '', sources: null })),
    microphoneReady: true, transcription: { ready: true, engines: [] }, build: '1'
  });
  server.answer = async (path, body) => {
    if (server.down) throw new Error('down');
    if (body) server.calls.push({ path, ...body });
    if (path === '/api/models') return { models: [], listed: true };
    const session = sessions.find(({ id }) => id === body?.id);
    if (path === '/api/sessions') {
      if (body.action === 'rename') session.name = body.name.trim() || refuse('Write a name for the session.');
      if (body.action === 'select') server.active = session;
      if (body.action === 'context') {
        const { action, id, ...context } = body;
        session.context = { ...context, workspace: context.workspace.replace('~', '/home') };
      }
    }
    if (path === '/api/questions') {
      const asked = server.active.questions;
      if (body.action === 'delete') server.active.questions = asked.filter(({ id }) => id !== body.id);
      if (body.action === 'ask') Object.assign(asked.find(({ id }) => id === body.id), { status: 'queued' });
    }
    if (path === '/api/listen') {
      if (body.action !== 'stay') server.listening = body.action === 'start' ? (server.generation++, 'running') : 'idle';
      server.stillThere = null;
    }
    return server.snapshot();
  };
  return server;
}

const editing = (page) => page.shown('.session-edit').map((editor) => editor.dataset.mode);
const tool = (page, name, row = 0) => page.click(page.root.querySelectorAll(`#session-list [data-tool="${name}"]`)[row]);
const nameField = (page) => page.shown('.session-edit input')[0];

for (const safari of [true, false]) {
  test(`the buttons of a session editor work with the mouse in ${safari ? 'Safari' : 'Chrome'}`, async () => {
    const server = local({ contexts: [null, null] });
    const page = await open(server.answer);
    page.safari = safari;
    await tool(page, 'rename');
    page.type(nameField(page), 'Payments');
    await page.click(page.shown('.session-edit button')[0]);
    assert.deepEqual([server.sessions[0].name, editing(page)], ['Payments', []]);
    await tool(page, 'delete', 1);
    await page.click(page.shown('[data-confirm]')[0]);
    assert.deepEqual(server.calls.at(-1), { path: '/api/sessions', action: 'delete', id: 's1' });
  });
}

test('a question that arrives keeps the page still, the name being typed and the focus', async () => {
  const server = local({ questions: [question(1)] });
  const page = await open(server.answer);
  await tool(page, 'rename');
  nameField(page).value = 'Half a na';
  const field = nameField(page);
  server.active.questions = [question(2), ...server.active.questions];
  await page.refresh();
  assert.deepEqual([page.active === field, field.value, field.isConnected, page.scrolls], [true, 'Half a na', true, 0]);

  const copy = page.root.querySelectorAll('.copy').find((button) => button.closest('.history-item').textContent.includes('Answer 1.'));
  copy.focus();
  server.active.questions = [question(3), ...server.active.questions];
  await page.refresh();
  assert.ok(page.active === copy);
});

test('the name typed is kept on leaving the field, without turning off where the person goes', async () => {
  const server = local({ contexts: [null, null] });
  const page = await open(server.answer);
  await tool(page, 'rename');
  page.type(nameField(page), 'Weekly payments');
  await page.click(page.$('#workspace'));
  assert.deepEqual([server.sessions[0].name, page.active.id, editing(page)], ['Weekly payments', 'workspace', []]);
  await tool(page, 'rename');
  page.type(nameField(page), 'Another');
  await page.click(page.root.querySelectorAll('.session-row')[1]);
  assert.deepEqual([server.sessions[0].name, server.active.id], ['Another', 's1']);
  await tool(page, 'rename');
  page.type(nameField(page), 'Discarded');
  nameField(page).dispatch('keydown', { key: 'Escape' });
  await page.settle();
  await tool(page, 'rename');
  page.type(nameField(page), '  ');
  await page.click(page.$('#vocabulary'));
  assert.equal(server.sessions[0].name, 'Another');
});

test('a name that is not valid says so in the editor, which stays open', async () => {
  const page = await open(local().answer);
  await tool(page, 'rename');
  page.type(nameField(page), ' ');
  await page.click(page.shown('.session-edit button')[0]);
  assert.deepEqual([editing(page), page.shown('.session-error')[0].textContent], [['rename'], 'Write a name for the session.']);
});

test('the changes without saving come back with their session and after reloading', async () => {
  const server = local({ contexts: [CONTEXT, null] });
  const page = await open(server.answer);
  const message = () => page.$('#context-message').textContent;
  page.type(page.$('#vocabulary'), 'Kafka');
  assert.equal(message(), 'Unsaved changes.');
  await page.click(page.root.querySelectorAll('.session-row')[1]);
  assert.deepEqual([page.$('#vocabulary').value, page.$('#workspace').value, message()], ['', '', '']);
  await page.click(page.root.querySelectorAll('.session-row')[0]);
  assert.deepEqual([page.$('#vocabulary').value, page.$('#workspace').value, message()], ['Kafka', '/work/api', 'Unsaved changes.']);

  const spanish = await open(server.answer, { language: 'es', stored: page.stored });
  assert.deepEqual([spanish.$('#vocabulary').value, spanish.$('#context-message').textContent], ['Kafka', 'Cambios sin guardar.']);

  page.type(page.$('#workspace'), '~/api');
  page.$('#context-form').dispatch('submit');
  await page.settle();
  assert.deepEqual([message(), page.$('#workspace').value], ['Context saved.', '/home/api']);
  await page.refresh();
  assert.equal(message(), 'Context saved.');
  page.type(page.$('#vocabulary'), 'Kafka, Redis');
  assert.equal(message(), 'Unsaved changes.');
  page.type(page.$('#vocabulary'), 'Kafka');
  assert.equal(message(), '');
});

test('changes without saving never bring back what another tab changed', async () => {
  const server = local({ contexts: [{ ...CONTEXT, allow: ['secrets'] }] });
  const page = await open(server.answer);
  const allowed = () => page.root.querySelectorAll('input[name="allow"]').filter(({ checked }) => checked).map(({ value }) => value);
  page.run('mic.start = async () => {}');
  page.type(page.$('#vocabulary'), 'Kafka');
  server.active.context = { ...CONTEXT, workspace: '/work/web' };
  await page.refresh();
  assert.deepEqual([allowed(), page.$('#workspace').value, page.$('#vocabulary').value, page.$('#context-message').textContent],
    [[], '/work/web', 'Kafka', 'Unsaved changes.']);
  server.active.context = { ...server.active.context, workspace: '/work/app' };  // And right before this one saves.
  await page.run(`listen('microphone')`);
  assert.deepEqual(server.active.context, { ...CONTEXT, workspace: '/work/app', vocabulary: 'Kafka' });

  await page.run(`control('stop')`);
  page.type(page.$('#vocabulary'), 'Redis');
  server.active.context = { ...server.active.context, vocabulary: 'Redis' };
  await page.refresh();
  assert.equal(page.$('#context-message').textContent, '');
  // The conversation belongs to the folder it was written for.
  page.type(page.$('#session'), 'payments');
  server.active.context = { ...server.active.context, agent: 'codex' };
  await page.refresh();
  assert.deepEqual([page.run('selectedAgent()'), page.$('#session').value], ['claude', 'payments']);
});

test('listening with the folder emptied keeps the saved one and what the form says', async () => {
  const server = local({ contexts: [CONTEXT] });
  const page = await open(server.answer);
  page.run('mic.start = async () => {}');
  page.type(page.$('#workspace'), '');
  page.type(page.$('#vocabulary'), 'Kafka');
  await page.run(`listen('microphone')`);
  assert.deepEqual(server.active.context, { ...CONTEXT, vocabulary: 'Kafka' });
  assert.equal(server.calls.at(-1).vocabulary, 'Kafka');
});

test('the answer being read stays on its page when questions arrive', async () => {
  const server = local({ questions: [5, 4, 3, 2, 1].map((id) => question(id)) });
  const page = await open(server.answer);
  const shown = () => page.root.querySelectorAll('#history-list .history-item h3').map((title) => title.textContent.match(/\d+/)[0]).join();
  const arrive = async (id) => { server.active.questions = [question(id), ...server.active.questions]; await page.refresh(); };
  const list = page.$('#history-list');
  list.getBoundingClientRect = () => ({ top: -800, bottom: 300 });
  list.children.forEach((card, index) => { card.getBoundingClientRect = () => ({ top: -800 + index * 250, bottom: -550 + index * 250 }); });
  await arrive(6);
  assert.equal(shown(), '6,5,4,3,2,1');
  list.getBoundingClientRect = () => ({ top: 200, bottom: 1700 });  // Back at the top: the page is as long as the others.
  await arrive(7);
  assert.equal(shown(), '7,6,5,4,3');
});

test('a refused start is not kept on screen once the other tab stops', async () => {
  const server = local();
  const page = await open(server.answer);
  const answer = server.answer;
  server.listening = 'running';
  await page.refresh();
  server.answer = async (path, body) => (path === '/api/listen' ? refuse('Listening is already on, maybe in another tab.') : answer(path, body));
  const other = await open((path, body) => server.answer(path, body));
  await other.run(`listen('microphone')`);
  assert.deepEqual([other.$('#speech').hidden, other.$('#speech-status').textContent], [false, 'Listening is already on, maybe in another tab.']);
  server.listening = 'idle';
  await other.refresh();
  assert.equal(other.$('#speech').hidden, true);
});

test('"Web only" keeps the folder of the form out of sight', async () => {
  const server = local({ contexts: [CONTEXT] });
  const page = await open(server.answer);
  await page.choose('input[value="web"]');
  assert.equal(page.$('#workspace').value, '');
  page.$('#context-form').dispatch('submit');
  await page.settle();
  await page.refresh();
  assert.deepEqual([server.active.context.sources, page.$('#workspace').value], ['web', '']);
  await page.choose('input[value="folder"]');
  assert.equal(page.$('#workspace').value, '/work/api');
});

test('one check that fails is not a lost connection; a lost one keeps the answers and stops the listening on return', async () => {
  const server = local({ questions: [question(1)] });
  const page = await open(server.answer);
  page.run(`mic.start = async (mode) => { mic.mode = mode; mic.listening = true; }`);
  await page.run(`listen('microphone')`);
  server.down = true;
  await page.refresh();
  assert.equal(page.run('mic.active'), true);
  await page.refresh();
  await page.refresh();
  assert.deepEqual([page.run('mic.active'), page.root.querySelectorAll('#history-list .history-item').length, page.$('#preview-label').textContent],
    [false, 1, 'No connection']);
  server.down = false;
  await page.refresh();
  assert.deepEqual([server.listening, page.$('#state').textContent], ['idle', 'Listening stopped']);
});

test('listening tells the server the session, the language and the vocabulary on screen', async () => {
  for (const language of ['en', 'es']) {
    const server = local();
    const page = await open(server.answer, { language });
    page.run('mic.start = async () => {}');
    page.type(page.$('#vocabulary'), 'Kafka');
    await page.run(`listen('microphone')`);
    assert.deepEqual(server.calls.find(({ path }) => path === '/api/listen'),
      { path: '/api/listen', action: 'start', source: 'microphone', session: 's0', language, vocabulary: 'Kafka' });
  }
});

test('the keyboard goes on from the next card, or from the other button, when its own goes away', async () => {
  const many = [1, 2, 3, 4, 5, 6, 7].map((id) => question(8 - id, id === 1 ? { status: 'no_answer', suggestion: null } : {}));
  const server = local({ contexts: [CONTEXT], questions: many });
  const page = await open(server.answer);
  const cards = () => page.root.querySelectorAll('#history-list .history-item');
  cards()[0].querySelector('.ask').focus();
  cards()[0].querySelector('.ask').dispatch('click');
  await page.settle();
  assert.ok(page.active === cards()[0].querySelector('summary'));
  cards()[1].querySelector('.delete').focus();
  cards()[1].querySelector('.delete').dispatch('click');
  await page.settle();
  assert.ok(page.active === cards()[1].querySelector('summary'));
  assert.equal(server.calls.at(-1).session, 's0');
  const [newer, older] = page.root.querySelectorAll('#pager button');
  older.focus();
  older.dispatch('click');
  assert.ok(page.active === newer);
});

test('a detected question and the header name the agent as it is now', async () => {
  const server = local({ questions: [question(1, { status: 'detected', suggestion: null })] });
  const page = await open(server.answer);
  const note = () => page.$('#history-list .question-note').textContent;
  await page.choose('input[value="codex"]');
  assert.equal(note(), 'Save a folder or choose "Web only" to ask Codex.');
  server.active.context = { ...CONTEXT, agent: 'codex' };
  await page.refresh();
  assert.deepEqual([note(), page.$('#preview-label').textContent], ['Press Ask to send this question to Codex.', 'Codex linked']);
  server.agents = { claude: 'Claude Code' };
  await page.refresh();
  assert.deepEqual([note(), page.$('#preview-label').textContent],
    ['Codex is not installed. Choose another agent and save the context.', 'Codex not installed']);
});

test('after denying the microphone, the option that shows the inputs can be chosen again', async () => {
  let allowed = false;
  const media = {
    addEventListener() {},
    getUserMedia: async () => {
      if (!allowed) throw Object.assign(new Error(), { name: 'NotAllowedError' });
      return { getTracks: () => [] };
    },
    enumerateDevices: async () => [{ kind: 'audioinput', deviceId: allowed ? 'a' : '', label: allowed ? 'BlackHole 2ch' : '' }]
  };
  const page = await open(local().answer, { media });
  await page.choose('input[value="device"]');
  const inputs = page.$('#meeting-input');
  assert.notEqual(inputs.value, 'ask');
  assert.equal(page.$('#meeting-input-hint').textContent, 'Allow the microphone in your browser and try again.');
  allowed = true;
  inputs.value = 'ask';
  inputs.dispatch('change');
  await page.settle();
  assert.equal(inputs.value, 'a');
});

test('an answer keeps its code and its sentences', async () => {
  const page = await open(local().answer);
  const shape = (text) => {
    const container = page.document.createElement('div');
    page.run('renderAnswer')(container, text);
    return container.children.map((block) => [block.tag, ...(block.tag === 'ul' ? block.children : [block]).map(({ textContent }) => textContent)]);
  };
  assert.deepEqual(shape('Before\n```python\ndef a():\n\n    return 1\n```\nAfter ```b()```'),
    [['p', 'Before'], ['pre', 'def a():\n\n    return 1'], ['p', 'After b()']]);
  assert.deepEqual(shape('It is retried - **every 5 minutes** - and then it stops.'), [['p', 'It is retried - every 5 minutes - and then it stops.']]);
  assert.deepEqual(shape('Two options: - **One**: first - **Two**: second'), [['p', 'Two options:'], ['ul', 'One: first', 'Two: second']]);
  assert.deepEqual(shape('- **One**: first - **Two**: second\n- plain'), [['ul', 'One: first', 'Two: second', 'plain']]);
});

test('the edge of a control stands out 3 to 1 from the panel and from its own fill', () => {
  const styles = read('panel.css');
  const light = (color) => {
    const [red, green, blue] = [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16) / 255)
      .map((value) => (value <= .03928 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4));
    return .2126 * red + .7152 * green + .0722 * blue;
  };
  const edge = light(styles.match(/--edge: (#\w{6});/)[1]);
  for (const color of ['#0e1929', styles.match(/--panel: (#\w{6});/)[1], styles.match(/--background: (#\w{6});/)[1]]) {
    assert.ok((edge + .05) / (light(color) + .05) >= 3, color);
  }
  for (const control of ['.field input', '.choices-button', '.segmented', '.panel-language select', '.meeting-source select', '.session-edit input']) {
    assert.match(styles.split('\n').find((line) => line.startsWith(`${control} {`)), /border: 1px solid var\(--edge\)/, control);
  }
});

test('a long path without spaces breaks instead of widening the page, and an excerpt keeps its lines', () => {
  const styles = read('panel.css');
  assert.match(styles, /\.suggestion h3, \.suggestion p \{ overflow-wrap: anywhere; \}/);
  assert.match(styles, /\.session-edit p \{[^}]*overflow-wrap: anywhere;/);
  assert.match(styles, /\.evidence p \{[^}]*white-space: pre-wrap;/);
});

test('after an hour without a word the panel asks, counts the minute and closes with the answer', async () => {
  const server = local({ contexts: [CONTEXT] });
  const page = await open(server.answer);
  const dialog = page.$('#still-there');
  server.listening = 'running';
  await page.refresh();
  assert.equal(dialog.open, false);
  server.stillThere = 42;
  await page.refresh();
  assert.deepEqual([dialog.open, page.$('#still-there-seconds').textContent], [true, '42']);
  await page.click(page.$('#stay'));
  assert.deepEqual([dialog.open, server.listening, server.calls.at(-1)], [false, 'running', { path: '/api/listen', action: 'stay' }]);
  // Escape is an answer too: whoever pressed it is there.
  server.stillThere = 30;
  await page.refresh();
  assert.equal(dialog.dispatch('cancel').defaultPrevented, true);
  await page.refresh();
  assert.deepEqual([dialog.open, server.listening], [false, 'running']);
  server.stillThere = 30;
  await page.refresh();
  await page.click(page.$('#leave'));
  assert.deepEqual([dialog.open, server.listening], [false, 'idle']);
});
