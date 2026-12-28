// Captures the microphone and, in meeting mode, also the audio of the call: shared from a tab or screen, or read from
// an audio input that carries it (a virtual device such as BlackHole or VB-CABLE), which works in any browser.
class LocalMicrophone {
  constructor(onStatus, onText, transcribe, onDisconnect) {
    this.onStatus = onStatus;
    this.onText = onText;
    this.transcribe = transcribe;
    this.onDisconnect = onDisconnect;
    this.mode = null;
    this.listening = false;
    this.stream = null;
    this.shared = null;
    this.audio = null;
    this.node = null;
    this.capture = null;  // This turn of listening. Its last phrases are transcribed after it stops, even during the next one.
    this.level = 0;
    this.request = null;
    this.queued = [];
    this.lastSignal = 0;
    this.lastFrame = 0;
    this.reportedQuiet = false;
    this.monitor = null;
    this.meetingInput = '';  // Empty: share a tab or screen. Otherwise, the id of the input that carries the call.
  }

  get active() {
    return this.listening;
  }

  get waiting() {
    if (this.mode !== 'meeting') return t('Microphone on. Waiting for a question.');
    return this.stream ? t('Listening to the meeting and your microphone. Waiting for a question.')
      : t('Listening only to the meeting audio, without your microphone. Waiting for a question.');
  }

  // `generation` is the turn of listening of the local process that the phrases belong to.
  async start(mode = 'microphone', generation = null) {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia || !window.AudioContext) {
      throw new Error(t('Open the local panel in a browser with microphone access.'));
    }
    this.mode = mode;
    const capture = { generation, listened: false, stopped: false, message: '', close: null };
    this.capture = capture;
    try {
      if (mode === 'meeting') await this.shareMeeting(media);
      // Something stopped the capture while the person chose what to share.
      if (capture.stopped) throw new Error(capture.message || t('Audio processing was interrupted. Start listening again.'));
      this.onStatus(t('Preparing audio capture.'));
      await this.prepare(capture, { sampleRate: 16000 });
      this.onStatus(t('Waiting for microphone permission.'));
      try {
        this.stream = await media.getUserMedia({ audio: {
          channelCount: 1, autoGainControl: true, echoCancellation: true, noiseSuppression: true
        } });
      } catch (error) {
        // In a meeting, the shared audio is enough to hear the others even without the microphone.
        if (mode !== 'meeting') throw error;
      }
      // Something stopped the capture while the browser asked for permission.
      if (!this.audio) throw new Error(capture.message || t('Audio processing was interrupted. Start listening again.'));
      for (const source of [this.stream, this.shared]) {
        if (!source) continue;
        const [track] = source.getAudioTracks();
        const message = source === this.shared ? t('You stopped sharing the meeting audio.') : t('The microphone is no longer available.');
        // Sharing may have stopped while the browser asked for the microphone, before anyone was watching.
        if (track.readyState === 'ended') throw new Error(message);
        track.addEventListener('ended', () => this.disconnect(message), { once: true });
      }
      try {
        this.connect();
      } catch (error) {
        if (error.name !== 'NotSupportedError') throw error;
        // Firefox may refuse a microphone whose rate is not that of the audio: then the worklet converts it.
        this.node.disconnect();
        this.audio.close().catch(() => {});
        await this.prepare(capture, {});
        this.connect();
      }
      await this.audio.resume();
      // The microphone or the shared audio ended meanwhile, and that already stopped the capture.
      if (!this.audio) throw new Error(capture.message || t('Audio processing was interrupted. Start listening again.'));
      this.lastFrame = this.lastSignal = performance.now();
      this.monitor = setInterval(() => this.checkSignal(), 1000);
      this.listening = capture.listened = true;
      this.onStatus(this.waiting);
    } catch (error) {
      this.stop();
      if (error.name === 'NotAllowedError') throw new Error(t('Allow the microphone in your browser and try again.'));
      if (error.name === 'NotFoundError') throw new Error(t('The browser found no available microphone.'));
      if (error.name === 'NotReadableError') throw new Error(t('The microphone could not be opened. Close any other program that is using it and try again.'));
      throw error;
    }
  }

  async prepare(capture, options) {
    const audio = new AudioContext(options);
    this.audio = audio;
    await audio.audioWorklet.addModule('/microphone-worklet.js');
    // Something stopped the capture meanwhile.
    if (this.audio !== audio) throw new Error(capture.message || t('Audio processing was interrupted. Start listening again.'));
    // The worklet reads one channel: the browser mixes the two of a stereo call into it.
    this.node = new AudioWorkletNode(audio, 'meetintune-capture',
      { outputChannelCount: [1], channelCount: 1, channelCountMode: 'explicit' });
    this.node.port.onmessage = (event) => {
      if (event.data.samples) this.enqueue({ ...event.data, capture });
      else if (event.data.stopped) capture.close?.();
      else if (!capture.stopped) this.updateMeter(event.data);
    };
    this.node.onprocessorerror = () => this.disconnect(t('Audio processing was interrupted. Start listening again.'));
  }

  // The node adds up its inputs: a single queue of sentences for your voice and everyone else's.
  connect() {
    for (const source of [this.stream, this.shared]) {
      if (source) this.audio.createMediaStreamSource(new MediaStream(source.getAudioTracks().slice(0, 1))).connect(this.node);
    }
    this.node.connect(this.audio.destination);
  }

  async shareMeeting(media) {
    if (this.meetingInput) {
      this.onStatus(t('Opening the meeting audio input.'));
      try {
        // As it comes: the call is already clean, and echo cancellation would erase the voices it carries.
        this.shared = await media.getUserMedia({ audio: { deviceId: { exact: this.meetingInput },
          echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      } catch (error) {
        if (error.name === 'NotAllowedError') throw new Error(t('Allow the microphone in your browser and try again.'));
        throw new Error(t('The audio device of the meeting is not available. Choose another one in Meeting audio.'));
      }
      return;
    }
    // Only Chromium browsers include the audio when sharing; Firefox and Safari share the image alone.
    if (!media.getDisplayMedia || !sharesTabAudio()) {
      throw new Error(t('This browser does not share the audio of a tab. In Meeting audio, choose Audio device, or use Chrome, Edge or another Chromium-based browser.'));
    }
    this.onStatus(t('Choose the meeting tab or screen and turn on the option to share audio.'));
    try {
      this.shared = await media.getDisplayMedia({
        video: true,
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        systemAudio: 'include',
        selfBrowserSurface: 'exclude'
      });
    } catch {
      throw new Error(t('The meeting was not shared. Choose the tab or screen of the call to listen to it.'));
    }
    // The video track stays open unused: Chromium requires it to share the audio.
    if (!this.shared.getAudioTracks().length) {
      this.shared.getTracks().forEach((track) => track.stop());
      throw new Error(t('The meeting was shared without audio. Try again and turn on the option to also share audio.'));
    }
  }

  disconnect(message) {
    if (!this.mode) return;
    this.stop(message);
    this.onDisconnect();
  }

  updateMeter({ level, speaking }) {
    this.lastFrame = performance.now();
    this.level = level;
    if (speaking) {
      const newPhrase = this.lastFrame - this.lastSignal > 750 || this.reportedQuiet;
      this.lastSignal = this.lastFrame;
      this.reportedQuiet = false;
      if (newPhrase && !this.request) this.onStatus(t('Receiving audio. The sentence is checked after a pause.'));
    }
    this.onText();
  }

  checkSignal() {
    if (!this.active || this.request) return;
    const now = performance.now();
    const tracks = [this.stream, this.shared].flatMap((source) => source?.getAudioTracks() || []);
    if (tracks.every((track) => track.muted) || this.audio.state !== 'running' || now - this.lastFrame > 3000) {
      this.onStatus(t('The browser stopped delivering audio. Stop and start listening again.'));
      this.reportedQuiet = true;
    } else if (!this.reportedQuiet && now - this.lastSignal > 8000) {
      this.onStatus(t('Listening. No voice with enough signal yet.'));
      this.reportedQuiet = true;
    }
  }

  async enqueue(clip) {
    const { capture } = clip;
    if (!capture.listened) return;
    if (this.request) {
      // What was being said when it stopped is the last thing that arrives: it always fits.
      if (capture.stopped || this.queued.filter((item) => item.capture === capture).length < 4) {
        this.queued.push(clip);
        this.tellChecking();
      } else this.onStatus(t('There is audio waiting to be checked. Wait for a pause before continuing.'));
      return;
    }
    const request = Object.assign(new AbortController(), { capture });
    this.request = request;
    this.tellChecking();
    try {
      const { text, continuation } = await this.transcribe(encodeWav(clip.samples), request.signal, clip);
      // The next turn of listening has its own messages; the question of the previous one still gets its card.
      if (this.request !== request || capture !== this.capture) return;
      if (capture.stopped) {
        if (text) this.onText(text);
        if (capture.message) this.onStatus(capture.message);
      } else if (text) {
        this.onStatus(t('Last question detected'));
        this.onText(text);
      } else {
        this.onStatus(continuation ? t('Listening to the rest of the question…') : this.waiting);
      }
    } catch (error) {
      // Once stopped, a connection that fails is told by the panel itself: here only the check is over.
      if (!request.signal.aborted && capture === this.capture) this.onStatus((capture.stopped && error.offline && capture.message) || error.message);
    } finally {
      if (this.request === request) {
        this.request = null;
        const next = this.queued.shift();
        if (next) this.enqueue(next);
      }
    }
  }

  tellChecking() {
    const { stopped, message } = this.capture;
    // The phrase in progress may be from the previous turn of listening.
    const checking = [this.request, ...this.queued].some((item) => item?.capture === this.capture);
    if (stopped && message && checking) this.onStatus(`${message} ${t('Checking the last thing it heard…')}`);
  }

  // Releases the microphone and the shared audio at once. What was already recorded is still transcribed.
  stop(message = '') {
    const { capture, node, audio } = this;
    clearInterval(this.monitor);
    this.monitor = null;
    this.reportedQuiet = false;
    for (const source of [this.stream, this.shared]) source?.getTracks().forEach((track) => track.stop());
    this.stream = this.shared = this.node = this.audio = null;
    this.level = 0;
    this.mode = null;
    this.listening = false;
    if (!capture || capture.stopped) return;
    capture.stopped = true;
    capture.message = message;
    if (message) this.onStatus(message);
    this.tellChecking();
    capture.close = () => {
      capture.close = null;
      node?.disconnect();
      audio?.close().catch(() => {});
    };
    if (!node || !capture.listened) {
      capture.close();
      return;
    }
    node.onprocessorerror = null;
    node.port.postMessage('stop');
    setTimeout(() => capture.close?.(), 1000);  // If the audio was suspended, the worklet does not answer.
  }

  // The page is closing: nothing else can be sent.
  discard() {
    this.request?.abort();
    this.request = null;
    this.queued.length = 0;
    if (this.capture) this.capture.listened = false;
    this.stop();
  }
}

// Chromium browsers say so: Firefox and Safari do not expose these brands, and they do not share tab audio either.
function sharesTabAudio() {
  return Boolean(navigator.userAgentData?.brands?.some(({ brand }) => brand === 'Chromium'));
}

function encodeWav(samples) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const data = new DataView(bytes);
  for (const [offset, id] of [[0, 'RIFF'], [8, 'WAVE'], [12, 'fmt '], [36, 'data']]) {
    Array.from(id, (letter, index) => data.setUint8(offset + index, letter.charCodeAt(0)));
  }
  data.setUint32(4, bytes.byteLength - 8, true);
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, 16000, true);
  data.setUint32(28, 32000, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  data.setUint32(40, samples.length * 2, true);
  const peak = samples.reduce((max, sample) => Math.max(max, Math.abs(sample)), 0);
  const gain = peak > 0 && peak < .2 ? Math.min(8, .2 / peak) : 1;
  for (let index = 0; index < samples.length; index++) {
    data.setInt16(44 + index * 2, Math.max(-1, Math.min(1, samples[index] * gain)) * 32767, true);
  }
  return bytes;
}
