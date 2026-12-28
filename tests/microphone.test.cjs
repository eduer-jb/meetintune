const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function capture(sampleRate = 16000) {
  const messages = [];
  let Processor;
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../meetintune/panel/microphone-worklet.js'), 'utf8'), {
    sampleRate,
    AudioWorkletProcessor: class {
      constructor() {
        this.port = { postMessage: (message) => messages.push(message) };
      }
    },
    registerProcessor: (_name, implementation) => { Processor = implementation; },
  });
  return { processor: new Processor(), messages };
}

function feed(processor, amplitude, blocks) {
  const frame = Float32Array.from({ length: 128 }, (_, index) => amplitude * Math.sin(index));
  for (let block = 0; block < blocks; block++) processor.process([[frame]]);
}

test('captures a quiet voice below the previous threshold after a pause', () => {
  const { processor, messages } = capture();
  feed(processor, .0006, 60);
  feed(processor, .0055, 90);
  feed(processor, 0, 230);
  const clips = messages.filter(({ samples }) => samples);
  assert.equal(clips.length, 1);
  assert.ok(clips[0].samples.length > 16000);
});

test('keeps quiet background and a brief click out of the transcription queue', () => {
  const { processor, messages } = capture();
  feed(processor, .0008, 100);
  feed(processor, .08, 2);
  feed(processor, 0, 230);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  assert.ok(messages.some(({ level }) => level === 0));
});

test('keeps a pause after a short opening in a single question', () => {
  const { processor, messages } = capture();
  feed(processor, .008, 70);
  feed(processor, 0, 175);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  feed(processor, .008, 70);
  feed(processor, 0, 230);
  assert.equal(messages.filter(({ samples }) => samples).length, 1);
});

test('ends a question at its pause even with steady background noise', () => {
  const { processor, messages } = capture();
  const clips = () => messages.filter(({ samples }) => samples);
  feed(processor, .004, 2500);
  const before = clips().length;
  feed(processor, .03, 150);
  feed(processor, .004, 240);
  assert.equal(clips().length, before + 1);
  assert.ok(clips()[before].samples.length < 16000 * 5);
});

test('sends a long question after a brief pause', () => {
  const { processor, messages } = capture();
  feed(processor, .008, 300);
  feed(processor, 0, 100);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  feed(processor, 0, 30);
  assert.equal(messages.filter(({ samples }) => samples).length, 1);
});

const clipsOf = (messages) => messages.filter(({ samples }) => samples);

test('without a long pause, cuts at a gap between sentences and passes the rest on', () => {
  const { processor, messages } = capture();
  feed(processor, 0, 40);
  // Three sentences of 4, 4 and 5 s, 0.55 s apart: the limit of 11 s falls in the middle of the third.
  for (const seconds of [4, 4, 5]) {
    feed(processor, .02, seconds * 125);
    feed(processor, 0, 69);
  }
  feed(processor, 0, 200);
  const [first, second, ...more] = clipsOf(messages);
  assert.equal(more.length, 0);
  const seconds = ({ samples }) => samples.length / 16000;
  assert.ok(seconds(first) > 8.6 && seconds(first) < 9.5, String(seconds(first)));
  assert.ok(second.samples.length > 16000 * 5);
  // Nothing is lost or repeated between both, and each says where its voice is.
  assert.ok(Math.abs(second.start - first.end - .55) < .03);
  assert.ok(Math.abs(second.end - second.start - 5) < .03);
});

test('without any gap, cuts the phrase where it is', () => {
  const { processor, messages } = capture();
  // Speech with only the brief silences of its consonants.
  for (let block = 0; block < 1500; block += 25) {
    feed(processor, .02, 20);
    feed(processor, .0005, 5);
  }
  const [first] = clipsOf(messages);
  assert.equal(first.samples.length, 16000 * 11);
});

test('on stop, hands over the phrase being recorded and records nothing else', () => {
  const { processor, messages } = capture();
  feed(processor, .02, 200);
  processor.port.onmessage({ data: 'stop' });
  assert.equal(clipsOf(messages).length, 1);
  assert.equal(messages[messages.length - 1].stopped, true);
  const before = messages.length;
  assert.equal(processor.process([[new Float32Array(128).fill(.02)]]), false);
  assert.equal(messages.length, before);
});

// The panel class with a fake browser: `transcribe` returns what each phrase resolves to, when the test says so.
function microphone({ getUserMedia, getDisplayMedia, resume, onlyAt } = {}) {
  const track = () => ({ readyState: 'live', muted: false, stopped: false, stop() { this.stopped = true; }, addEventListener(_name, end) { this.end = end; } });
  const tracks = [];
  const nodes = [];
  const statuses = [];
  const texts = [];
  const calls = [];
  class AudioContext {
    constructor({ sampleRate = 48000 } = {}) { this.sampleRate = sampleRate; this.state = 'running'; this.audioWorklet = { addModule: async () => {} }; this.closed = false; }
    createMediaStreamSource() {
      if (onlyAt && this.sampleRate !== onlyAt) throw Object.assign(new Error('different sample-rate'), { name: 'NotSupportedError' });
      return { connect: (node) => { node.sources = (node.sources || 0) + 1; } };
    }
    async resume() { await resume?.(tracks); }
    async close() { this.closed = true; }
  }
  class AudioWorkletNode {
    constructor(context, _name, options) {
      Object.assign(this, { context, options, sent: [], port: { postMessage: (message) => this.sent.push(message) } });
      nodes.push(this);
    }
    connect() {}
    disconnect() {}
  }
  class MediaStream { constructor(list) { this.list = list; } getTracks() { return this.list; } getAudioTracks() { return this.list; } }
  const window = { AudioContext };
  const scope = { window, AudioContext, AudioWorkletNode, MediaStream, AbortController, performance, setTimeout, clearInterval,
    setInterval: () => 0, t: (text) => text,
    navigator: { userAgentData: { brands: [{ brand: 'Chromium' }] }, mediaDevices: { getDisplayMedia, getUserMedia: getUserMedia || (async () => { tracks.push(track()); return new MediaStream([tracks[tracks.length - 1]]); }) } } };
  vm.runInNewContext(`${fs.readFileSync(path.join(__dirname, '../meetintune/panel/microphone.js'), 'utf8')}
this.LocalMicrophone = LocalMicrophone;`, scope);
  const ended = [];
  const mic = new scope.LocalMicrophone((status) => statuses.push(status), (text) => text !== undefined && texts.push(text),
    (_audio, signal, clip) => new Promise((resolve, reject) => calls.push({ generation: clip.capture.generation, signal, resolve, reject })),
    () => ended.push(true));
  const say = (node, start = 1, end = 2) => node.port.onmessage({ data: { samples: new Float32Array(160), start, end } });
  return { mic, nodes, tracks, statuses, texts, calls, ended, say };
}
const turn = () => new Promise((resolve) => setImmediate(resolve));

test('a browser that only gives its own rate is heard the same, without the sounds that do not fit', () => {
  for (const rate of [8000, 22050, 44100, 48000, 96000]) {
    const say = (frequency) => {
      const { processor, messages } = capture(rate);
      const voiced = Math.round(rate * 3 / 128);
      for (let block = 0; block < voiced + Math.round(rate * 1.2 / 128); block++) {
        const frame = Float32Array.from({ length: 128 }, (_, index) =>
          (block < voiced ? .1 * Math.sin(2 * Math.PI * frequency * (block * 128 + index) / rate) : 0));
        assert.equal(processor.process([[frame]]), true);
      }
      return messages.filter(({ samples }) => samples);
    };
    const [clip, ...rest] = say(440);
    assert.equal(rest.length, 0);
    assert.ok(Math.abs(clip.samples.length / 16000 - 3.92) < .05, `${rate}: ${clip.samples.length}`);
    assert.ok(Math.abs(clip.end - clip.start - 3) < .05);
    const middle = clip.samples.slice(16000, 32000);
    assert.ok(Math.abs(Math.sqrt(middle.reduce((sum, sample) => sum + sample * sample, 0) / 16000) - .1 / Math.SQRT2) < .002);
    // What is left after taking the tone away is noise of the conversion.
    for (const frequency of [440, 3000]) {
      const tone = say(frequency)[0].samples.slice(16000, 32000);
      const part = (wave) => tone.reduce((sum, sample, index) => sum + sample * wave(2 * Math.PI * frequency * index / 16000), 0) / 8000;
      const [sine, cosine] = [part(Math.sin), part(Math.cos)];
      const level = Math.hypot(sine, cosine);
      const noise = Math.sqrt(tone.reduce((sum, sample, index) => {
        const angle = 2 * Math.PI * frequency * index / 16000;
        return sum + (sample - sine * Math.sin(angle) - cosine * Math.cos(angle)) ** 2;
      }, 0) / 8000);
      assert.ok(level > .06 && level < .11 && noise < level / 30, `${rate} ${frequency}: ${level} ${noise}`);
    }
    let crossings = 0;
    for (let index = 1; index < middle.length; index++) crossings += middle[index - 1] < 0 && middle[index] >= 0;
    assert.ok(Math.abs(crossings - 440) <= 1, `${rate}: ${crossings} Hz`);
    if (rate > 22050) assert.deepEqual(say(11000), []);
  }
});

test('what was shared is released if listening stopped while the person chose it', async () => {
  const shared = { readyState: 'live', stop() { this.stopped = true; }, addEventListener() {} };
  let choose;
  const { mic, nodes, tracks } = microphone({ getDisplayMedia: () => new Promise((resolve) => { choose = resolve; }) });
  const started = mic.start('meeting', 4);
  await turn();
  mic.stop('The local process is not available.');
  choose({ getTracks: () => [shared], getAudioTracks: () => [shared], getVideoTracks: () => [] });
  await assert.rejects(started, /local process/);
  assert.ok(shared.stopped);
  assert.equal(mic.active, false);
  assert.deepEqual([nodes.length, tracks.length], [0, 0]);
});

test('Firefox: a microphone of another rate is captured at the rate of the browser', async () => {
  const { mic, nodes, calls, statuses, say } = microphone({ onlyAt: 48000 });
  await mic.start('microphone', 3);
  assert.deepEqual(nodes.map(({ context }) => [context.sampleRate, context.closed]), [[16000, true], [48000, false]]);
  assert.equal(nodes[1].sources, 1);
  assert.equal(mic.active, true);
  say(nodes[1]);
  assert.equal(calls[0].generation, 3);
  mic.stop('Listening stopped.');
  nodes[1].port.onmessage({ data: { stopped: true } });
  assert.ok(nodes[1].context.closed);
  assert.ok(statuses.length);
});

test('stopping releases the microphone at once and still transcribes what was recorded', async () => {
  const { mic, nodes, tracks, statuses, texts, calls, say } = microphone();
  await mic.start('microphone', 7);
  say(nodes[0]);
  say(nodes[0]);
  mic.stop('Listening stopped.');
  assert.ok(tracks[0].stopped);
  assert.equal(mic.active, false);
  assert.deepEqual(nodes[0].sent, ['stop']);
  assert.equal(calls[0].signal.aborted, false);
  say(nodes[0]);  // The end of the phrase that was being said.
  nodes[0].port.onmessage({ data: { stopped: true } });
  assert.ok(nodes[0].context.closed);
  for (const text of ['', '', 'What does the retry job do?']) {
    assert.equal(statuses[statuses.length - 1], 'Listening stopped. Checking the last thing it heard…');
    calls[calls.length - 1].resolve({ text });
    await turn();
  }
  assert.deepEqual(calls.map(({ generation }) => generation), [7, 7, 7]);
  assert.deepEqual(texts, ['What does the retry job do?']);
  assert.equal(statuses[statuses.length - 1], 'Listening stopped.');
});

test('the last phrases of a turn of listening do not touch the next one', async () => {
  const { mic, nodes, statuses, texts, calls, say } = microphone();
  await mic.start('microphone', 1);
  say(nodes[0]);
  mic.stop('Listening stopped.');
  await mic.start('microphone', 2);
  const before = statuses.length;
  say(nodes[1]);
  say(nodes[0]);
  calls[0].resolve({ text: 'Late question of the first turn?' });
  await turn();
  assert.equal(calls[1].generation, 2);
  calls[1].resolve({ text: 'Question of the second turn?' });
  await turn();
  calls[2].reject(new Error('Whisper could not transcribe the last audio chunk.'));
  await turn();
  assert.deepEqual(calls.map(({ generation }) => generation), [1, 2, 1]);
  assert.deepEqual(texts, ['Question of the second turn?']);
  assert.deepEqual(statuses.slice(before), ['Last question detected']);
  assert.ok(mic.active);
});

test('only says that it is checking while a phrase of its own turn is left', async () => {
  const { mic, nodes, statuses, calls, say } = microphone();
  const last = () => statuses[statuses.length - 1];
  await mic.start('microphone', 1);
  say(nodes[0]);
  mic.stop('Listening stopped.');
  await mic.start('microphone', 2);
  mic.stop('Listening stopped.');
  assert.equal(last(), 'Listening stopped.');  // What is being checked is from the first turn.
  say(nodes[1]);
  assert.equal(last(), 'Listening stopped. Checking the last thing it heard…');
  calls[0].resolve({ text: '' });
  await turn();
  calls[1].reject(Object.assign(new Error('The local process is not available.'), { offline: true }));
  await turn();
  assert.equal(last(), 'Listening stopped.');
});

test('a last phrase that fails says why, and closing the page drops what is left', async () => {
  const { mic, nodes, statuses, calls, say } = microphone();
  await mic.start('microphone', 1);
  say(nodes[0]);
  mic.stop('Listening stopped.');
  calls[0].reject(new Error('Whisper could not transcribe the last audio chunk.'));
  await turn();
  assert.equal(statuses[statuses.length - 1], 'Whisper could not transcribe the last audio chunk.');
  await mic.start('microphone', 2);
  say(nodes[1]);
  mic.discard();
  say(nodes[1]);
  assert.ok(calls[1].signal.aborted);
  assert.equal(calls.length, 2);
});

test('mixes a stereo call into the one channel the worklet reads', async () => {
  const { mic, nodes } = microphone();
  await mic.start();
  const { channelCount, channelCountMode } = nodes[0].options;
  assert.deepEqual([channelCount, channelCountMode], [1, 'explicit']);
});

test('does not stay listening when the microphone ends while it starts', async () => {
  const { mic, ended } = microphone({ resume: async (tracks) => tracks[0].end() });
  await assert.rejects(mic.start(), /The microphone is no longer available/);
  assert.equal(mic.active, false);
  assert.equal(ended.length, 1);
});

test('explains a microphone that another program is using', async () => {
  const { mic } = microphone({ getUserMedia: async () => { throw Object.assign(new Error('Could not start audio source'), { name: 'NotReadableError' }); } });
  await assert.rejects(mic.start(), /Close any other program that is using it/);
});
