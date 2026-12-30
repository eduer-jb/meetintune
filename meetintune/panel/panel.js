const $ = (id) => document.getElementById(id);
const canvas = $('waveform');
const stillThere = $('still-there');
let asked = null;  // The state the question was last drawn from.
let leavesAt = 0;
let countdown = null;
let pageTitle = '';
const graph = canvas.getContext('2d');
const sessionList = $('session-list');
const workspace = $('workspace');
const session = $('session');
const agentModel = $('agent-model');
const modelChoices = new ChoiceList(agentModel, $('agent-model-list'), (model) => {
  wantedModel = model;
  edited();
});
const agentOptions = Array.from(document.querySelectorAll('input[name="agent"]'));
const languageOptions = Array.from(document.querySelectorAll('input[name="language"]'));
const replyOptions = Array.from(document.querySelectorAll('input[name="reply"]'));
const sourceOptions = Array.from(document.querySelectorAll('input[name="sources"]'));
const selectedSources = () => sourceOptions.find((option) => option.checked)?.value || 'folder';
// A function, because the texts are translated once the catalog is loaded.
const sourceHint = (sources) => ({
  folder: t('The agent answers only with the files in the folder. Nothing is searched on the internet.'),
  both: t('It answers with the folder and searches the web for what is not there. The agent is told not to put content from your files in its searches, but nothing blocks it: for a confidential project, choose "Folder only".'),
  web: t('It uses no folder: it answers with web searches and cites the page. The question it heard goes out to the internet.')
})[sources];
const questionCount = (count) => (count === 1 ? t('{count} question', { count }) : t('{count} questions', { count }));
const allowOptions = Array.from(document.querySelectorAll('input[name="allow"]'));
const allowed = () => allowOptions.filter((option) => option.checked).map((option) => option.value);
const agentSetups = Array.from(document.querySelectorAll('.setup[data-agent]'));
let connected = false;
let microphoneReady = false;
let transcription = null;
let state = { state: 'idle', seconds: 0, context: null, message: '' };
let busy = false;
let micGeneration = null;
let revision = 0;
let lastForm = '';
// The last message about an action and where it goes: next to the control that caused it.
let note = { place: 'context-message', text: '', failed: false };
let failures = 0;
// Why listening did not start. If it was because another tab was listening, it is no longer true once that one stops.
let refusal = '';
// The listening that was on when the connection was lost: the server still counts it as active.
let lostGeneration = null;
// What the person chose in the form, even if the selected agent does not allow it: back on one that does, it reappears.
let wantedSources = 'folder';
// In "Web only" the field of the folder says that it is not used, and the folder waits here.
let restingFolder = '';
let formAgent = 'claude';
const linkedByAgent = {};
const modelByAgent = {};
// The models of the account in each agent, as its own program gives them.
const modelLists = {};
const loadingModels = new Set();
// The saved model or the one chosen in the list; empty, the default.
let wantedModel = '';
let engineNote = null;
let lastSessions = '';
let shownSession = null;
let rowMode = null;
let lastDelete = -Infinity;

function write(id, value) {
  const element = $(id);
  if (element.textContent !== value) element.textContent = value;
}

// The access key stays in this browser. The first time it comes in exchange for the single-use code in the start
// link: the key does not travel in the link, and an invalid code does not replace a key that works.
let accessKey = '';
try {
  accessKey = localStorage.getItem('meetintune-key') || '';
} catch {
  // Without storage, the key lasts as long as the tab.
}
async function enter() {
  const code = new URLSearchParams(location.hash.slice(1)).get('entry');
  if (!code) return;
  history.replaceState(null, '', location.pathname);
  try {
    const response = await fetch('/api/enter', { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-MeetInTune-Language': i18n.language }, body: JSON.stringify({ code }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    accessKey = result.key;
    try {
      localStorage.setItem('meetintune-key', accessKey);
    } catch {
      // Same as above.
    }
  } catch (error) {
    if (!accessKey) spentLink = error.message || '';
  }
}
// Pasting the link in a tab that already has the panel open only changes the anchor.
window.addEventListener('hashchange', () => started.then(enter).then(refresh));
let spentLink = '';
let needsKey = '';

let build = null;
async function api(path, body) {
  const options = { cache: 'no-store', headers: { 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options).catch(() => { throw new Error(t('The local process is not available.')); });
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error(t('The local panel did not recognize the action. Close Meet in Tune and open it again to load the current version.'));
  }
  needsKey = response.status === 401 ? spentLink || result.error : '';
  if (response.ok) spentLink = '';
  if (!response.ok) throw new Error(result.error || t('The local process is not available.'));
  return result;
}

function sessionRow({ id, name, questions, agent, folder, sources, tokens }, listening) {
  // The row is kept: replacing it would close the editor or drop the click that is on it.
  const item = Array.from(sessionList.children).find((row) => row.dataset.id === id)
    || $('session-item').content.firstElementChild.cloneNode(true);
  const mode = rowMode?.id === id ? rowMode.mode : null;
  const row = item.querySelector('.session-row');
  item.dataset.id = id;
  row.setAttribute('aria-current', String(id === state.session));
  row.disabled = listening;
  item.querySelector('.session-name').textContent = name;
  item.querySelector('.session-count').textContent = String(questions);
  item.querySelector('.session-count').setAttribute('aria-label', questionCount(questions));
  const place = { agent: agentNames[agent], folder };
  item.querySelector('.session-detail').textContent = sources === 'web' ? t('{agent} on the web', place)
    : !folder ? t('No context folder')
      : sources === 'both' ? t('{agent} in {folder} and the web', place) : t('{agent} in {folder}', place);
  const total = tokenTotal(tokens);
  const spent = item.querySelector('.session-tokens');
  spent.hidden = !total;
  if (total) {
    spent.textContent = t('{count} tokens', { count: shortNumber(total) });
    spent.title = `${t('{count} tokens in this session.', { count: wholeNumber(total) })} ${tokenDetail(tokens)}`;
  }
  const summary = item.querySelector('.export');
  summary.href = `/api/export?session=${encodeURIComponent(id)}`;
  summary.hidden = !questions;
  item.querySelector('[data-tool="delete"]').disabled = listening;
  row.hidden = item.querySelector('.session-tools').hidden = Boolean(mode);
  const input = item.querySelector('input');
  if (input.closest('.session-edit').hidden) input.value = name;
  for (const editor of item.querySelectorAll('.session-edit')) editor.hidden = editor.dataset.mode !== mode;
  const failure = item.querySelector('.session-error');
  failure.hidden = !(mode && rowMode.error);
  failure.textContent = failure.hidden ? '' : rowMode.error;
  item.querySelector('.session-question').textContent = !questions ? t('Delete "{name}"?', { name })
    : questions === 1 ? t('Delete "{name}" and its question?', { name })
      : t('Delete "{name}" and its {count} questions?', { name, count: questions });
  return item;
}

// Opens in a row the name editor ('rename') or the delete confirmation ('delete'); null closes them.
function editRow(id, mode) {
  rowMode = mode ? { id, mode } : null;
  render();
  const item = sessionList.querySelector(`[data-id="${id}"]`);
  const target = item?.querySelector(mode === 'rename' ? 'input' : mode === 'delete' ? '[data-confirm]' : '.session-row');
  target?.focus();
  if (mode === 'rename') target?.select();
}

function micStatus(message) {
  $('speech').hidden = false;
  write('speech-status', message);
}

function selectedAgent() {
  return agentOptions.find((option) => option.checked)?.value || 'claude';
}

const questionHistory = new QuestionHistory({
  list: $('history-list'), template: $('question-card'), pager: $('pager'),
  onFollow: async (id) => {
    try {
      const { opened } = await api('/api/questions', { action: 'open', id, session: state.session });
      return t('{agent} opened in Terminal with this question.', { agent: opened });
    } catch (error) {
      return error.message;
    }
  },
  onAsk: async (id) => {
    try {
      state = await api('/api/questions', { action: 'ask', id, session: state.session });
      render();
      return '';
    } catch (error) {
      return error.message;
    }
  },
  onDelete: (id) => {
    // After a delete, the next card moves up under the pointer: a double click must not delete it too.
    if (performance.now() - lastDelete < 500) return;
    lastDelete = performance.now();
    let failure = '';
    return run(async () => {
      const inHistory = $('history-list').contains(document.activeElement);
      state = await api('/api/questions', { action: 'delete', id, session: state.session });
      render();
      if (inHistory && !(state.questions || []).length) $('empty').focus({ preventScroll: true });
    }, (error) => { failure = error.message; }).then(() => failure);
  }
});

const mic = new LocalMicrophone(micStatus, (text) => {
  if (text !== undefined) write('speech-text', text);
  drawSignal();
}, async (audio, signal, { capture, start, end }) => {
  const response = await fetch('/api/audio', {
    method: 'POST', signal,
    headers: { 'Content-Type': 'audio/wav', 'X-MeetInTune-Generation': String(capture.generation), 'X-MeetInTune-Key': accessKey,
      'X-MeetInTune-Start': String(Math.round(start * 1000)), 'X-MeetInTune-End': String(Math.round(end * 1000)),
      'X-MeetInTune-Language': i18n.language },
    body: audio
  }).catch((error) => {
    // The browser says it in its own language and words.
    throw signal.aborted ? error : Object.assign(new Error(t('The local process is not available.')), { offline: true });
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || t('Local transcription did not respond.'));
  return result;
}, () => {
  // During another action this does nothing: `refresh` stops the local process afterwards.
  if (state.state !== 'idle') control('stop');
});

function renderSessions(locked, listening) {
  const sessions = state.sessions || [];
  const sessionsKey = JSON.stringify([sessions, state.session, rowMode, listening]);
  if (sessionsKey !== lastSessions) {
    const focused = sessionList.contains(document.activeElement) ? document.activeElement : null;
    arrange(sessionList, sessions.map((item) => sessionRow(item, listening)));
    const current = sessionList.querySelector('[aria-current="true"]');
    if (focused && (!focused.isConnected || focused.closest('[hidden]'))) {
      const own = focused.isConnected && focused.closest('.session-item').querySelector('.session-row:not([hidden])');
      (own || current)?.focus({ preventScroll: true });
    }
    if (current && shownSession !== state.session) {
      // Only the list moves: `scrollIntoView` would also move the page under whoever reads an answer.
      const [list, row] = [sessionList, current].map((element) => element.getBoundingClientRect());
      sessionList.scrollTop += Math.min(0, row.top - list.top) || Math.max(0, row.bottom - list.bottom);
      shownSession = state.session;
    }
    lastSessions = sessionsKey;
  }
  // The name is not part of the form: renaming the session does not discard what is being typed.
  const formKey = JSON.stringify([state.session, state.context]);
  let filled = false;
  if (formKey !== lastForm) {
    const form = { ...savedForm(), ...drafts.get(state.session) };
    workspace.value = form.workspace;
    restingFolder = '';
    session.value = form.session;
    wantedModel = form.model;
    $('vocabulary').value = form.vocabulary;
    formAgent = form.agent;
    wantedSources = form.sources;
    for (const key of Object.keys(linkedByAgent)) delete linkedByAgent[key];
    for (const key of Object.keys(modelByAgent)) delete modelByAgent[key];
    for (const option of agentOptions) option.checked = option.value === form.agent;
    for (const option of languageOptions) option.checked = option.value === form.language;
    for (const option of replyOptions) option.checked = option.value === form.reply;
    for (const option of sourceOptions) option.checked = option.value === form.sources;
    for (const option of allowOptions) option.checked = form.allow.includes(option.value);
    lastForm = formKey;
    filled = true;
  }
  for (const control of [workspace, session, agentModel, $('vocabulary'), $('save-context'), $('new-session')]) control.disabled = locked;
  for (const option of agentOptions) option.disabled = locked || !(option.value in (state.agents || {}));
  for (const option of languageOptions) option.disabled = locked;
  for (const option of replyOptions) option.disabled = locked;
  for (const option of allowOptions) option.disabled = locked;
  renderModels();
  // A missing agent shows how to install it; once detected, the guide goes away and its option turns on.
  for (const setup of agentSetups) setup.hidden = !connected || setup.dataset.agent in (state.agents || {});
  // The web is only offered with an agent that can search without opening the rest of its permissions.
  const searches = (state.web || []).includes(selectedAgent());
  const shown = connected && !searches ? 'folder' : wantedSources;
  for (const option of sourceOptions) option.checked = option.value === shown;
  for (const option of sourceOptions) option.disabled = locked || (option.value !== 'folder' && !searches);
  const onlyWeb = selectedSources() === 'web';
  const another = searches && selectedAgent() === 'opencode' && selectedSources() !== 'folder'
    ? ` ${t('OpenCode searches through another company: Exa, unless your OpenCode settings name another.')}` : '';
  write('sources-hint', searches || !connected ? sourceHint(selectedSources()) + another
    : `${sourceHint('folder')} ${t('{agent} cannot search the web from the panel yet.', { agent: agentNames[selectedAgent()] })}`);
  if (onlyWeb) {
    workspace.disabled = true;
    restingFolder = workspace.value || restingFolder;
    workspace.value = '';
  } else if (restingFolder) {
    workspace.value = restingFolder;
    restingFolder = '';
  }
  workspace.placeholder = onlyWeb ? t('Not used with "Web only"') : t('Folder path');
  $('choose-folder').disabled = (connected && locked) || onlyWeb;
  const unlinked = (state.unlinked || []).includes(selectedAgent());
  if (unlinked || onlyWeb) session.disabled = true;
  session.placeholder = onlyWeb ? t('Needs a context folder')
    : unlinked ? t('Not available in {agent}', { agent: agentNames[selectedAgent()] })
      : t('Name or ID in {agent}', { agent: agentNames[selectedAgent()] });
  // Another tab may have saved the same: then there is nothing left to save here.
  if (filled && connected && drafts.has(state.session)) drafts.set(state.session, unsaved());
}

// OpenCode has more models when the session lets it use the plugins of the person.
function listKey(agent) {
  return agent === 'opencode' && (state.context?.allow || []).includes('extensions') ? `${agent}+` : agent;
}

// The previous list stays in sight while the new one arrives.
async function loadModels(agent) {
  const key = listKey(agent);
  if (loadingModels.has(key)) return;
  loadingModels.add(key);
  let list = { models: [], listed: false };
  try {
    list = await api('/api/models', { agent });
  } catch {
    // The hint says the list did not arrive.
  }
  loadingModels.delete(key);
  modelLists[key] = list;
  render();
}

function renderModels() {
  const agent = selectedAgent();
  const installed = agent in (state.agents || {});
  const list = modelLists[listKey(agent)];
  if (connected && installed && !list) loadModels(agent);
  const models = list?.models || [];
  const given = state.models?.[agent];
  const known = models.some(({ id }) => id === wantedModel);
  const saved = state.context?.agent === agent ? state.context.model : '';
  const unlisted = [...new Set([saved, wantedModel])].filter((model) => model && !models.some(({ id }) => id === model));
  if (!installed) agentModel.disabled = true;
  modelChoices.update([
    // Without a choice, the model given in the terminal counts and, without one, the default of the agent.
    { value: '', text: given ? t('{model} (from the terminal)', { model: given }) : t('Default') },
    // The saved model stays in sight, also after choosing another one, even if the account no longer lists it.
    ...unlisted.map((id) => ({ value: id, text: id })),
    ...models.filter(({ more }) => !more).map(({ id, name }) => ({ value: id, text: name })),
    ...models.filter(({ more }) => more).map(({ id, name }) => ({ value: id, text: name, group: t('More models') }))
  ], wantedModel);
  const place = { agent: agentNames[agent] };
  $('agent-model-hint').toggleAttribute('data-warning', Boolean(connected && installed && list?.listed && wantedModel && !known));
  write('agent-model-hint', !connected || !installed ? '' : !list ? t('Looking for the models of your account in {agent}…', place)
    : !list.listed ? t('{agent} did not give the models of your account. Its default still works.', place)
      : wantedModel && !known ? t('This model is not among those of your account in {agent}.', place) : '');
}

// One option per transcription engine. A missing one stays off and its download guide appears below.
function renderEngineChoice(engines, active) {
  const options = $('engine-options');
  $('engine-choice').hidden = engines.length < 2;
  const key = JSON.stringify(engines.map((engine) => engine.key));
  if (options.dataset.key !== key) {
    options.replaceChildren(...engines.map((engine) => {
      const label = document.createElement('label');
      const input = Object.assign(document.createElement('input'), { type: 'radio', name: 'engine', value: engine.key });
      const text = Object.assign(document.createElement('span'), { textContent: engine.name });
      label.append(input, text);
      return label;
    }));
    options.dataset.key = key;
  }
  const locked = busy || mic.active || state.state !== 'idle';
  for (const input of options.querySelectorAll('input')) {
    const engine = engines.find((item) => item.key === input.value);
    input.checked = input.value === active;
    input.disabled = locked || !engine.ready;
  }
  for (const setup of document.querySelectorAll('.setup[data-engine]')) {
    const engine = engines.find((item) => item.key === setup.dataset.engine);
    setup.hidden = !engine || engine.ready;
    // Only the missing steps are shown: whoever already has the program only downloads the model.
    for (const step of setup.querySelectorAll('[data-needs]')) step.hidden = Boolean(engine?.[step.dataset.needs]);
  }
}
$('engine-options').addEventListener('change', (event) => {
  run(async () => {
    transcription = await api('/api/transcription', { engine: event.target.value });
    microphoneReady = transcription.ready;
  }, (error) => micStatus(error.message));
});

// Says what transcribes and whether it is ready, so listening that does not start has a visible explanation.
function renderEngine() {
  const engine = $('engine');
  engine.hidden = !connected || !transcription;
  if (engine.hidden) return;
  const { ready, program, modelFile, model, vad } = transcription;
  renderEngineChoice(transcription.engines || [], transcription.active);
  engine.dataset.ready = String(ready);
  write('engine-state', ready
    ? [t('Transcribing with {engine}, on this computer', { engine: transcription.name || transcription.engine }),
      t('model {model}', { model }),
      vad === null ? '' : vad ? t('voice detector on') : t('no voice detector'),
      transcription.vocabulary === false ? t('does not use the vocabulary') : ''].filter(Boolean).join(' · ')
    : !program ? t('Transcription unavailable: Whisper is not installed.')
      : !modelFile ? t('Transcription unavailable: the Whisper {model} model is missing.', { model })
        : t('Transcription unavailable.'));
}

function render() {
  renderEngine();
  const running = state.state === 'running';
  const paused = state.state === 'paused';
  const active = running || paused || mic.active;
  const inMeeting = mic.active && mic.mode === 'meeting';
  const onMicrophone = mic.active && !inMeeting;
  const configured = connected && Boolean(state.context);
  const agent = state.context?.agent || selectedAgent();
  const agentName = agentNames[agent];
  const installed = agent in (state.agents || {});
  const lost = !connected && Boolean(state.session);
  const questions = state.questions || [];
  document.querySelector('.signal').dataset.state = mic.active || running ? 'running' : state.state;
  write('preview-label', inMeeting ? t('Listening to the meeting') : onMicrophone ? t('Microphone on')
    : needsKey ? t('No access key') : lost ? t('No connection') : !configured ? t('No context folder')
      : installed ? t('{agent} linked', { agent: agentName }) : t('{agent} not installed', { agent: agentName }));
  write('state', inMeeting ? t('Listening to the meeting') : onMicrophone ? t('Listening to the microphone')
    : paused ? t('Paused')
      : running ? (state.lastText ? t('Question detected') : t('Waiting for questions')) : t('Listening stopped'));
  // Without the key this browser cannot use the panel: reloading it, which is what that button does, changes nothing.
  write('toggle-label', onMicrophone ? t('Stop microphone') : needsKey ? t('Access key needed') : !connected ? t('Open local panel')
    : configured ? t('Listen to microphone') : t('Test microphone'));
  $('toggle').disabled = busy || (active && !onMicrophone) || Boolean(needsKey && !onMicrophone);
  write('meeting-start', inMeeting ? t('Stop meeting') : t('Listen to meeting'));
  $('meeting-start').hidden = !connected;
  $('meeting-start').disabled = busy || (active && !inMeeting);
  meetingInput.disabled = busy || mic.active;
  for (const option of meetingSources) option.disabled = busy || mic.active;
  $('stop').disabled = busy || !active;
  $('pause').hidden = !configured || state.input !== 'meeting' || !active || mic.active;
  $('pause').disabled = busy;
  write('pause', paused ? t('Resume analysis') : t('Pause analysis'));
  $('transcriber-start').hidden = !configured || !state.transcriber;
  $('transcriber-start').disabled = active || busy;
  const seconds = Math.floor(state.seconds);
  write('elapsed', `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`);

  renderSessions(!connected || active || busy, active);
  renderNote();
  write('notice', needsKey || (!connected
    ? t('The folder picker and the microphone are in the local panel.')
    : t('Each session keeps its own folder, agent and questions. The linked conversation is optional.')));

  const count = (wanted) => questions.filter(({ status }) => status === wanted).length;
  const work = [count('processing') && t('{count} in progress', { count: count('processing') }),
    count('queued') && t('{count} queued', { count: count('queued') })].filter(Boolean).join(', ');
  write('history-status', work || (connected ? agentName : ''));
  // Another session starts at its newest questions, not at the page shown for the previous one.
  if (questionHistory.session !== state.session) questionHistory.reset();
  questionHistory.session = state.session;
  if (state.system) Object.assign(document.documentElement.dataset, { os: state.system, arch: state.arch });
  questionHistory.render(questions, { agent: agentName, saved: Boolean(state.context), installed });
  $('empty').hidden = questions.length > 0;
  write('empty', needsKey || state.message || (configured
    ? t('Questions left open in the call appear here, each with a suggested answer. The newest comes first.')
    : t('Choose a folder or "Web only" so {agent} can answer. Meanwhile you can test the detection.', { agent: agentName })));
  $('connection-message').hidden = !state.message || !questions.length;
  write('connection-message', state.message || '');
  askStillThere();
  if (!mic.active && state.input === 'meeting' && state.lastText) {
    micStatus(t('Last question detected in the meeting'));
    write('speech-text', state.lastText);
  }
  drawSignal();
}

// The local process counts the minute and stops the listening: a tab in the background may not get to.
function askStillThere() {
  if (state === asked) return;
  asked = state;
  const left = connected && state.state === 'running' ? state.stillThere ?? null : null;
  if (left === null) {
    clearInterval(countdown);
    countdown = null;
    if (stillThere.open) stillThere.close();
    if (pageTitle) document.title = pageTitle;
    pageTitle = '';
    return;
  }
  leavesAt = Date.now() + left * 1000;
  if (!stillThere.open) stillThere.showModal();
  if (!countdown) {
    pageTitle = document.title;
    document.title = t('Are you still there?');
    countdown = setInterval(countDown, 1000);
  }
  countDown();
}

function countDown() {
  const left = Math.max(0, Math.ceil((leavesAt - Date.now()) / 1000));
  write('still-there-seconds', String(left));
  stillThere.style.setProperty('--left', left);
}

function stay() {
  return run(async () => { state = await api('/api/listen', { action: 'stay' }); }, (error) => { state.message = error.message; });
}

function drawSignal() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const scale = Math.min(2, window.devicePixelRatio || 1);
  const pixelWidth = Math.round(width * scale);
  const pixelHeight = Math.round(height * scale);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  graph.setTransform(scale, 0, 0, scale, 0, 0);
  graph.clearRect(0, 0, width, height);
  const activity = mic.active ? Math.min(1, mic.level * 8) : (state.state === 'running' && state.lastText ? .5 : 0);
  if (!width || !height) return;
  const palette = graph.createLinearGradient(0, 0, width, 0);
  palette.addColorStop(0, '#4381a7');
  palette.addColorStop(.5, '#7fe7d6');
  palette.addColorStop(1, '#526a9c');
  graph.fillStyle = palette;
  const bars = Math.floor((width - 36) / 5);
  for (let index = 0; index < bars; index++) {
    const position = index / bars;
    const envelope = Math.exp(-((position - .45) ** 2) / .034);
    const pattern = Math.abs(Math.sin(index * 1.27) * Math.cos(index * .55));
    const bar = 2 + height * envelope * pattern * .55 * activity;
    graph.fillRect(18 + index * 5, (height - bar) / 2, 2.5, bar);
  }
}

async function refresh() {
  const snapshotRevision = revision;
  if (busy) return;
  try {
    const next = await api('/api/status');
    if (busy || snapshotRevision !== revision) return;
    connected = true;
    failures = 0;
    // The local process restarted or the panel changed: reload so the old code does not keep running.
    if (build && next.build && next.build !== build && !mic.active) return location.reload();
    build = build || next.build;
    if (refusal && state.state !== 'idle' && next.state === 'idle') {
      if ($('speech-status').textContent === refusal) $('speech').hidden = true;
      refusal = '';
    }
    microphoneReady = next.microphoneReady;
    transcription = next.transcription || null;
    state = next;
    // The "Check again" note is cleared once it is no longer true.
    if (engineNote && Boolean((transcription?.engines || []).find((item) => item.key === engineNote.key)?.ready) !== engineNote.ready) {
      engineNote = null;
      write('engine-message', '');
    }
    if (mic.active && micGeneration !== null && (state.state !== 'running' || state.generation !== micGeneration)) {
      micGeneration = null;
      mic.stop(state.message || t('Listening ended.'));
    } else if (!mic.active && micGeneration !== null && state.state === 'running' && state.generation === micGeneration) {
      // The audio ended during another action, or the order to stop did not arrive: nobody is listening anymore.
      return control('stop');
    }
    render();
    if (lostGeneration !== null && state.state === 'running' && state.generation === lostGeneration) await control('stop');
    else lostGeneration = null;
  } catch {
    if (needsKey) render();
    // A single check that fails is not a lost connection: the microphone and what is on screen stay.
    if (connected && snapshotRevision === revision && (needsKey || ++failures >= 3)) {
      connected = false;
      if (micGeneration !== null) {
        lostGeneration = micGeneration;
        micGeneration = null;
        mic.stop(t('The connection to the local process was lost. Listening stopped.'));
      }
      state = { ...state, state: 'idle', message: t('The connection to the local process was lost.') };
      render();
    }
  }
}

function tell(text, { failed = false, place = 'context-message' } = {}) {
  note = { place, text, failed };
  renderNote();
}

// The message says whether it went well or not: with the same look, an error reads as a success.
function renderNote() {
  for (const place of ['session-message', 'folder-message', 'agent-message', 'context-message']) {
    const unsaved = place === 'context-message' && !(note.place === place && note.text) && drafts.has(state.session);
    write(place, unsaved ? t('Unsaved changes.') : note.place === place ? note.text : '');
    $(place).toggleAttribute('data-warning', !unsaved && note.failed);
    $(place).toggleAttribute('data-quiet', unsaved);
  }
}

async function run(action, report = (error) => tell(error.message, { failed: true })) {
  if (busy) return;
  // During the action the controls are disabled and the browser takes focus away from them: afterwards it goes back.
  const focused = document.activeElement;
  busy = true;
  revision++;
  render();
  try {
    await action();
  } catch (error) {
    report(error);
  } finally {
    busy = false;
    render();
    if (focused && focused !== document.body && document.activeElement === document.body
      && focused.isConnected && !focused.disabled) focused.focus({ preventScroll: true });
  }
}

function control(action) {
  return run(async () => {
    // The microphone is released first: it does not wait for the local process.
    if (action === 'stop' && mic.active) mic.stop(t('Listening stopped.'));
    const next = await api('/api/listen', { action, session: action === 'start' ? state.session : undefined });
    if (action === 'stop') micGeneration = null;
    if (action === 'start') {
      $('speech').hidden = true;
      write('speech-text', '');
    }
    state = next;
  }, (error) => {
    state.message = error.message;
  });
}

// mode: 'microphone' listens only to your voice; 'meeting' adds the shared audio of the call.
function listen(mode) {
  if (mic.active) {
    control('stop');
    return;
  }
  if (!connected) {
    openLocalPanel();
    return;
  }
  return run(async () => {
    write('speech-text', '');
    if (!microphoneReady) throw new Error(t('Local Whisper is not available yet. Check the model installation.'));
    if (mode === 'meeting' && fromDevice() && !chosenInput()) {
      throw new Error(t('Choose the device that carries the call. Your microphone is added on its own.'));
    }
    await saveFormIfChanged();
    const { language, vocabulary } = formContext();
    state = await api('/api/listen', { action: 'start', source: 'microphone', session: state.session, language, vocabulary });
    micGeneration = state.generation;
    try {
      mic.meetingInput = chosenInput();
      await mic.start(mode, micGeneration);
    } catch (error) {
      micGeneration = null;
      state = await api('/api/listen', { action: 'stop' });
      throw error;
    }
  }, (error) => {
    refusal = error.message;
    micStatus(error.message);
  });
}

// The download carries the key in a header, like everything else: in the address it would stay in the download history.
async function downloadSummary(link) {
  try {
    const response = await fetch(link.href, { cache: 'no-store',
      headers: { 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } });
    if (!response.ok) throw new Error();
    const file = document.createElement('a');
    file.href = URL.createObjectURL(await response.blob());
    file.download = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1] || 'session.md';
    file.click();
    setTimeout(() => URL.revokeObjectURL(file.href), 1000);
  } catch {
    tell(t('The summary could not be downloaded. Try again.'), { failed: true, place: 'session-message' });
  }
}

function openLocalPanel() {
  // Served by the panel, it is its own address (the port may differ); opened as a file, the default one.
  location.assign(location.protocol === 'file:' ? 'http://127.0.0.1:8767/' : '/');
}

// The context saved in the session or, without one, what the form proposes.
function savedForm() {
  return {
    sources: 'folder', model: '', workspace: '', session: '', vocabulary: '', language: i18n.language, reply: 'same', allow: [],
    // The first installed agent: a missing one could not be saved.
    agent: agentOptions.find((option) => option.value in (state.agents || {}))?.value || 'claude',
    ...state.context
  };
}

// In "Web only" the folder is only kept for later: the server does not give it to the agent.
function formContext() {
  return {
    sources: selectedSources(), agent: selectedAgent(), model: wantedModel,
    workspace: (workspace.value || restingFolder).trim(), session: selectedSources() === 'web' ? '' : session.value.trim(),
    vocabulary: $('vocabulary').value.trim(),
    language: languageOptions.find((option) => option.checked)?.value || i18n.language,
    reply: replyOptions.find((option) => option.checked)?.value || 'same',
    allow: allowed()
  };
}

// Fields that only make sense together: the model and the conversation belong to an agent, and the conversation to a folder.
const TIED = [['agent', 'model', 'session'], ['workspace', 'session']];

// Only the fields that differ from the saved context, or null: the others may change in another tab, and a permission
// turned off there must not come back from here.
function unsaved() {
  const saved = savedForm();
  const form = formContext();
  const changed = Object.keys(form).filter((key) => String(form[key]) !== String(saved[key]));
  if (!changed.length) return null;
  const kept = new Set([...changed, ...TIED.filter((fields) => fields.some((key) => changed.includes(key))).flat()]);
  const written = { ...form, sources: wantedSources, session: session.value };
  return Object.fromEntries([...kept].map((key) => [key, written[key]]));
}

// What was written in the form of each session and not saved: it comes back with the session, also after reloading
// the page to change its language.
const drafts = {
  kept: new Map(),
  get: (id) => drafts.kept.get(id),
  has: (id) => drafts.kept.has(id),
  set(id, form) {
    if (form) drafts.kept.set(id, form);
    else drafts.kept.delete(id);
    try {
      sessionStorage.setItem('meetintune-drafts', JSON.stringify([...drafts.kept]));
    } catch {
      // Without storage, they last until the page is reloaded.
    }
  }
};
try {
  drafts.kept = new Map(JSON.parse(sessionStorage.getItem('meetintune-drafts') || '[]'));
} catch {
  // Same as above.
}

function edited(message = '', options) {
  drafts.set(state.session, unsaved());
  tell(message, options);
  render();
}

async function saveForm() {
  const id = state.session;
  await catchUp();
  state = await api('/api/sessions', { action: 'context', id, ...formContext() });
  drafts.set(id, null);
  lastForm = '';  // The server may have written it in another way, such as the full path of the folder.
}

// What another tab has just saved goes into the form before this one saves its own changes. If it opened a different
// session, nothing changes here and the local process refuses the action.
async function catchUp() {
  const next = await api('/api/status');
  if (next.session !== state.session) return;
  state = next;
  render();
}

// Whoever picks the context and presses Listen without saving expects answers: the form saves itself.
async function saveFormIfChanged() {
  // Without a folder it cannot be saved, and the rest of the form would not count: the saved one stays.
  if (selectedSources() !== 'web' && !workspace.value.trim() && state.context?.workspace) {
    workspace.value = state.context.workspace;
    drafts.set(state.session, unsaved());
  }
  const form = formContext();
  if (!(form.workspace || form.sources === 'web') || !(form.agent in (state.agents || {}))) return;
  if (state.context && !unsaved()) return;
  await saveForm();
  tell(t('Context saved.'));
}

function changeSession(body, message) {
  rowMode = null;
  const place = 'session-message';
  return run(async () => {
    state = await api('/api/sessions', body);
    if (body.action === 'delete') drafts.set(body.id, null);
    tell(message, { place });
  }, (error) => tell(error.message, { failed: true, place }));
}

$('choose-folder').addEventListener('click', () => {
  if (!connected) {
    openLocalPanel();
    return;
  }
  run(async () => {
    const selected = await api('/api/folder', {});
    if (selected.workspace) {
      if (workspace.value !== selected.workspace) session.value = '';
      workspace.value = selected.workspace;
      edited(t('Save the session to use this folder.'), { place: 'folder-message' });
    }
  }, (error) => tell(error.message, { failed: true, place: 'folder-message' }));
});
$('context-form').addEventListener('submit', (event) => {
  event.preventDefault();
  run(async () => {
    await saveForm();
    tell(t('Context saved.'));
  });
});
for (const field of [workspace, session, $('vocabulary')]) field.addEventListener('input', () => edited());
// The options have their own listeners, which run before this one.
$('context-form').addEventListener('change', () => edited());
sessionList.addEventListener('click', (event) => {
  const id = event.target.closest('.session-item')?.dataset.id;
  const tool = event.target.closest('[data-tool]')?.dataset.tool;
  if (!id) return;
  const summary = event.target.closest('.export');
  if (summary) {
    event.preventDefault();
    downloadSummary(summary);
  } else if (tool) editRow(id, tool);
  else if (event.target.closest('[data-cancel]')) editRow(id, null);
  else if (event.target.closest('[data-confirm]')) changeSession({ action: 'delete', id }, t('Session deleted.'));
  else if (event.target.closest('.session-row') && id !== state.session) changeSession({ action: 'select', id }, '');
});
sessionList.addEventListener('submit', (event) => {
  event.preventDefault();
  const id = event.target.closest('.session-item').dataset.id;
  // A name that is not valid leaves the editor open, with the reason under it.
  run(async () => {
    state = await api('/api/sessions', { action: 'rename', id, name: event.target.querySelector('input').value });
    rowMode = null;
    tell(t('Name saved.'), { place: 'session-message' });
  }, (error) => { rowMode = { id, mode: 'rename', error: error.message }; });
});
// Safari does not focus a button on a click: without this, pressing one of the editor would close it before the click.
sessionList.addEventListener('mousedown', (event) => {
  if (event.target.closest('.session-edit') && event.target.tagName !== 'INPUT') event.preventDefault();
});
sessionList.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && rowMode) editRow(rowMode.id, null);
});
// Leaving the editor closes it. The name typed is kept, as everything else on the form; Escape discards it.
sessionList.addEventListener('focusout', (event) => {
  const editor = event.target.closest('.session-edit');
  // Going to another window also takes the focus away, but the field is still the active one.
  if (!editor || !rowMode || busy || editor.contains(event.relatedTarget) || document.activeElement === event.target) return;
  const leaving = rowMode;
  if (leaving.mode === 'rename') keepName(leaving.id, editor.querySelector('input').value.trim());
  const close = () => {
    if (rowMode !== leaving) return;
    rowMode = null;
    render();
  };
  // With the mouse it closes after the click: the rows below move up and the click would miss its button.
  if (pressing) document.addEventListener('pointerup', () => setTimeout(close), { once: true });
  else close();
});
let pressing = false;
document.addEventListener('pointerdown', () => { pressing = true; }, true);
for (const type of ['pointerup', 'pointercancel']) document.addEventListener(type, () => { pressing = false; }, true);

// Apart from `run`, which would turn off the field or the button the person is going to.
async function keepName(id, name) {
  const row = (state.sessions || []).find((item) => item.id === id);
  if (!row || !name || name === row.name) return;
  row.name = name;
  revision++;
  try {
    await api('/api/sessions', { action: 'rename', id, name });
  } catch (error) {
    tell(error.message, { failed: true, place: 'session-message' });
  }
}
$('new-session').addEventListener('click', async () => {
  await changeSession({ action: 'create' }, t('Give it a name and choose its context folder.'));
  if (state.session) editRow(state.session, 'rename');
});
async function checkEngine(key) {
  await refresh();
  const engine = (transcription?.engines || []).find((item) => item.key === key);
  write('engine-message', engine?.ready ? t('{name} can now be selected.', { name: engine.name })
    : t('It is not there yet. Finish the download in Terminal and check again.'));
  engineNote = { key, ready: Boolean(engine?.ready) };
}
function detectAgents(announce) {
  const missing = agentSetups.filter((setup) => !setup.hidden).map((setup) => setup.dataset.agent);
  if (!missing.length || busy) return;
  if (!announce) {
    // Background check when coming back to the window: it does not block the form or the buttons.
    const at = revision;
    api('/api/agents', { action: 'detect' }).then((next) => {
      if (busy || at !== revision) return;
      const found = missing.filter((agent) => agent in next.agents).map((agent) => agentNames[agent]);
      if (!found.length) return;
      state = next;
      tell(t('{name} can now be selected.', { name: format().list.format(found) }), { place: 'agent-message' });
      render();
    }).catch(() => {});
    return;
  }
  run(async () => {
    state = await api('/api/agents', { action: 'detect' });
    const found = missing.filter((agent) => agent in state.agents).map((agent) => agentNames[agent]);
    tell(found.length ? t('{name} can now be selected.', { name: format().list.format(found) })
      : t('It is not there yet. Finish the installation in Terminal and check again.'), { place: 'agent-message' });
  }, (error) => tell(error.message, { failed: true, place: 'agent-message' }));
}
for (const setup of document.querySelectorAll('.setup')) {
  setup.addEventListener('click', async (event) => {
    const copy = event.target.closest('[data-copy]');
    if (event.target.closest('[data-detect]')) detectAgents(true);
    if (event.target.closest('[data-check]')) checkEngine(setup.dataset.engine);
    if (!copy) return;
    try {
      await navigator.clipboard.writeText(copy.previousElementSibling.textContent);
      copy.textContent = t('Copied');
    } catch {
      copy.textContent = t('Select the text');
    }
    setTimeout(() => { copy.textContent = t('Copy'); }, 1800);
  });
}
// Back from Terminal, the panel checks on its own whether the agent is now installed.
window.addEventListener('focus', () => {
  detectAgents(false);
  // The person may come back from signing in or from changing the account: the server gives the list again.
  if (connected && state.state === 'idle' && selectedAgent() in (state.agents || {})) loadModels(selectedAgent());
});
for (const option of agentOptions) {
  option.addEventListener('change', () => {
    // Each agent has its own conversations and models: what was typed is kept in case that agent is selected again.
    linkedByAgent[formAgent] = session.value;
    modelByAgent[formAgent] = wantedModel;
    formAgent = option.value;
    session.value = linkedByAgent[formAgent] ?? (state.context?.agent === formAgent ? state.context.session || '' : '');
    wantedModel = modelByAgent[formAgent] ?? (state.context?.agent === formAgent ? state.context.model || '' : '');
    // A list that failed is asked for again on coming back to its agent.
    if (modelLists[listKey(formAgent)]?.listed === false) delete modelLists[listKey(formAgent)];
    render();
  });
}
for (const option of sourceOptions) {
  option.addEventListener('change', () => {
    wantedSources = option.value;
    render();
  });
}
$('panel-language').addEventListener('change', (event) => {
  i18n.change(event.target.value);
  // Without storage the choice cannot be kept: the selector goes back to the language in use.
  event.target.value = i18n.language;
});
// Where the meeting audio comes from: shared from a browser tab (Chromium browsers only), or read from an audio device
// of this computer that carries the call, which works in any browser and also hears Zoom or Teams on the desktop.
const meetingInput = $('meeting-input');
const meetingSources = document.querySelectorAll('input[name="meeting-source"]');
const ASK_INPUTS = 'ask';
const INPUT_KEY = 'meetintune-meeting-input';
// Names of the virtual devices of each system: they go first, and one is chosen if nothing was chosen before.
const VIRTUAL = /blackhole|vb-audio|cable output|monitor of|loopback|soundflower|virtual/i;

function savedInput() {
  try {
    return localStorage.getItem(INPUT_KEY) || '';
  } catch {
    return '';
  }
}

function saveInput(value) {
  try {
    localStorage.setItem(INPUT_KEY, value);
  } catch {
    // Without storage the choice lasts until the page is reloaded.
  }
}

function fromDevice() {
  return document.querySelector('input[name="meeting-source"]:checked')?.value === 'device';
}

// The input that Listen to meeting reads, or '' to share a tab.
function chosenInput() {
  return fromDevice() && meetingInput.value !== ASK_INPUTS ? meetingInput.value : '';
}

// Before the browser allows the microphone the list has no names, only the option that asks for them.
function unnamedInputs() {
  return !meetingInput.options.length || Boolean(meetingInput.querySelector(`[value="${ASK_INPUTS}"]`));
}

let inputsDenied = false;

// The names of the inputs appear once the browser allows the microphone; before that, one option asks for it.
async function listInputs(ask = false) {
  renderMeetingInput();  // The browser may take a while to list the devices: the hint does not wait for it.
  const media = navigator.mediaDevices;
  if (!media?.enumerateDevices) return renderMeetingInput();
  if (ask) {
    try {
      (await media.getUserMedia({ audio: true })).getTracks().forEach((track) => track.stop());
      inputsDenied = false;
    } catch (error) {
      // Without the permission the list stays as it was, and the option keeps asking.
      inputsDenied = error.name === 'NotAllowedError';
    }
  }
  const inputs = (await media.enumerateDevices().catch(() => []))
    // "default" and "communications" are aliases of another input on the list.
    .filter((device) => device.kind === 'audioinput' && device.deviceId && !['default', 'communications'].includes(device.deviceId))
    .sort((a, b) => Number(VIRTUAL.test(b.label)) - Number(VIRTUAL.test(a.label)));
  const named = inputs.some((device) => device.label);
  const saved = savedInput();
  const options = [];
  if (named) {
    for (const device of inputs) options.push(new Option(device.label || t('Unnamed input'), device.deviceId));
    // Unplugged for a moment, the chosen device stays chosen: changing it on its own would leave the call unheard.
    if (saved && !inputs.some((device) => device.deviceId === saved)) options.push(new Option(t('The input chosen before'), saved));
  } else {
    if (saved) options.push(new Option(t('The input chosen before'), saved));
    options.push(new Option(t('Show the audio inputs of this computer…'), ASK_INPUTS));
  }
  // With the option already chosen, choosing it would not count as a change and nothing would ask again.
  if (!saved && !named) options.unshift(Object.assign(new Option(t('No device chosen'), ''), { hidden: true, disabled: true }));
  meetingInput.replaceChildren(...options);
  const virtual = inputs.find((device) => VIRTUAL.test(device.label));
  // Without a virtual device nothing is chosen: the first input is usually the microphone, which does not carry the call.
  if (saved) meetingInput.value = saved;
  else if (virtual) meetingInput.value = virtual.deviceId;
  else meetingInput.selectedIndex = named ? -1 : 0;
  if (fromDevice() && chosenInput()) saveInput(chosenInput());
  renderMeetingInput();
}

function renderMeetingInput() {
  const device = fromDevice();
  const chosen = Boolean(chosenInput());
  const denied = device && inputsDenied && unnamedInputs();
  const warning = denied || (!device && !sharesTabAudio());
  meetingInput.hidden = !device;
  $('meeting-input-setup').hidden = !device && !warning;
  $('meeting-input-hint').toggleAttribute('data-warning', warning);
  write('meeting-input-hint', denied ? t('Allow the microphone in your browser and try again.') : device
    ? chosen ? t('Listen to meeting reads this device and your microphone.')
      : t('Choose the device that carries the call. Your microphone is added on its own.')
    : warning ? t('This browser does not share the audio of a tab. Choose Audio device, or use Chrome, Edge or another Chromium-based browser.')
      : t('Listen to meeting asks which tab to share: choose the one with the call and turn on the option to also share its audio.'));
}

for (const option of meetingSources) {
  option.addEventListener('change', () => {
    if (!fromDevice()) saveInput('');
    // Asking for the microphone here shows the names of the devices, so the right one can be recognized.
    else if (!chosenInput() && unnamedInputs()) listInputs(true);
    else saveInput(chosenInput());
    renderMeetingInput();
  });
}

meetingInput.addEventListener('change', () => {
  if (meetingInput.value === ASK_INPUTS) {
    listInputs(true);
    return;
  }
  saveInput(meetingInput.value);
  renderMeetingInput();
});

if (savedInput()) document.querySelector('input[name="meeting-source"][value="device"]').checked = true;

navigator.mediaDevices?.addEventListener?.('devicechange', () => listInputs());

$('toggle').addEventListener('click', () => listen('microphone'));
$('meeting-start').addEventListener('click', () => listen('meeting'));
$('transcriber-start').addEventListener('click', () => control('start'));
$('pause').addEventListener('click', () => control(state.state === 'paused' ? 'resume' : 'pause'));
$('stay').addEventListener('click', stay);
$('leave').addEventListener('click', () => control('stop'));
stillThere.addEventListener('cancel', (event) => {  // Escape: whoever pressed it is there.
  event.preventDefault();
  stay();
});
$('stop').addEventListener('click', () => state.state !== 'idle' ? control('stop') : mic.stop(t('Listening stopped.')));
window.addEventListener('pagehide', () => {
  // Also while the browser asks for the microphone: the local process is already listening.
  if (mic.active || micGeneration !== null || lostGeneration !== null) {
    const shouldStop = micGeneration !== null || lostGeneration !== null;
    micGeneration = null;
    mic.discard();
    // `keepalive` lets the call finish even if the page closes; a `sendBeacon` cannot carry the key.
    if (shouldStop) {
      fetch('/api/listen', { method: 'POST', keepalive: true, body: '{"action":"stop"}',
        headers: { 'Content-Type': 'application/json', 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } }).catch(() => {});
    }
  }
});

// Nothing is drawn before the translations are loaded: every text on screen goes through them.
const started = i18n.start().then(() => {
  $('panel-language').value = i18n.language;
  render();
  listInputs();
  new ResizeObserver(drawSignal).observe(canvas.parentElement);
});
if (location.protocol === 'http:' || location.protocol === 'https:') {
  started.then(enter).then(() => {
    refresh();
    setInterval(refresh, 1200);
  });
}
