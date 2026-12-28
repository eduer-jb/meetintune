// Longest phrase sent in one piece and, when nobody pauses, how far back to look for the place to cut it.
const LONGEST = 11;
const LOOK_BACK = 6;
// Shortest silence that counts as a gap between words or sentences, not as a consonant.
const GAP = .12;
// What the transcription receives. A browser that cannot capture at this rate captures at its own, and it is converted here.
const RATE = 16000;
const BLOCK = 128;
const PLACES = 320;  // The exact ones for 44100 and 22050 Hz.

// From the rate of the browser to RATE. The filter removes first what does not fit in it, which would be heard as noise.
class Converter {
  constructor(rate) {
    this.step = rate / RATE;
    this.half = Math.ceil(Math.max(1, this.step) * 12);
    const cutoff = .9 / Math.max(1, this.step);
    // The new sample falls between two of the browser: one filter for each place it may have between them.
    this.filters = Array.from({ length: PLACES + 1 }, (_, place) => Float32Array.from({ length: this.half * 2 + 1 }, (_item, index) => {
      const x = index - this.half - place / PLACES;
      const wave = x ? Math.sin(Math.PI * cutoff * x) / (Math.PI * x) : cutoff;
      return Math.abs(x) > this.half ? 0 : wave * (.5 + .5 * Math.cos(Math.PI * x / this.half));
    }));
    this.input = new Float32Array(this.half * 2);
    this.next = this.half;  // Place in `input` of the next sample to write.
    this.block = new Float32Array(BLOCK);
    this.filled = 0;
  }

  // Calls `done` with each complete block.
  convert(samples, done) {
    const input = new Float32Array(this.input.length + samples.length);
    input.set(this.input);
    input.set(samples, this.input.length);
    for (; Math.floor(this.next) + this.half < input.length; this.next += this.step) {
      const place = Math.floor(this.next);
      const filter = this.filters[Math.round((this.next - place) * PLACES)];
      let sum = 0;
      for (let index = 0; index < filter.length; index++) sum += filter[index] * input[place - this.half + index];
      this.block[this.filled++] = sum;
      if (this.filled === BLOCK) {
        done(this.block);
        this.filled = 0;
      }
    }
    const used = Math.min(input.length, Math.floor(this.next) - this.half);
    this.input = input.slice(used);
    this.next -= used;
  }
}

class MeetInTuneCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.preRoll = [];
    this.buffer = null;
    this.noiseFloor = .0008;
    this.meter = 0;
    this.clock = 0;  // Samples since listening started: they tell how long the silence between two phrases was.
    this.stopped = false;
    this.converter = sampleRate === RATE ? null : new Converter(sampleRate);
    this.reset();
    // On stop, the phrase still being recorded is handed over instead of waiting for its pause.
    this.port.onmessage = () => {
      if (this.buffer) this.send(this.used, this.voiced, this.lastVoice);
      this.buffer = null;
      this.stopped = true;
      this.port.postMessage({ stopped: true });
    };
  }

  reset() {
    this.used = this.quiet = this.voiced = this.firstVoice = this.lastVoice = 0;
    this.gaps = [];
  }

  process(inputs) {
    if (this.stopped) return false;
    const input = inputs[0]?.[0];
    if (!input) return true;
    if (this.converter) this.converter.convert(input, (block) => this.listen(block));
    else this.listen(input);
    return true;
  }

  listen(input) {
    const energy = input.reduce((sum, sample) => sum + sample * sample, 0) / input.length;
    const level = Math.sqrt(energy);
    // The noise floor follows the recent minimum level: it drops fast and rises slowly, also during a sentence.
    // That way a steady noise (a fan, music in the call) stops counting as voice after a few seconds.
    this.noiseFloor += (Math.max(.0004, level) - this.noiseFloor) * (level < this.noiseFloor ? .1 : .0004);
    const threshold = Math.max(.0025, this.noiseFloor * 3);
    const speaking = level > threshold * (this.buffer ? .75 : 1);
    this.clock += input.length;
    this.meter += input.length;
    if (this.meter >= RATE / 20) {
      this.port.postMessage({ level, speaking });
      this.meter = 0;
    }

    if (!this.buffer && !speaking) {
      if (this.preRoll.length >= 40) this.preRoll.shift();
      this.preRoll.push(input.slice());
      return;
    }
    if (!this.buffer) {
      this.buffer = new Float32Array(RATE * LONGEST);
      for (const chunk of this.preRoll) this.append(chunk);
      this.preRoll.length = 0;
    }

    if (speaking) {
      this.markGap();
      this.firstVoice = this.firstVoice || this.clock;
      this.lastVoice = this.clock;
      this.voiced += input.length;
      this.quiet = 0;
    } else {
      this.quiet += input.length;
    }
    this.append(input);
    // A short sentence is usually the start of a question: wait longer before cutting it.
    const pause = RATE * (this.voiced < RATE * 2 ? 1.7 : .92);
    if (this.quiet > pause) {
      this.send(this.used, this.voiced, this.lastVoice);
      this.buffer = null;
      this.reset();
    } else if (this.used >= this.buffer.length) {
      this.cut();
    }
  }

  markGap() {
    if (this.quiet < RATE * GAP) return;
    this.gaps.push({ at: this.used - Math.round(this.quiet / 2), length: this.quiet, voiced: this.voiced,
      lastVoice: this.lastVoice, nextVoice: this.clock });
  }

  // Nobody paused long enough: the phrase is cut at the longest gap of its last seconds, which is usually the end of a
  // sentence, and the rest starts the next one. Without a gap, it is cut where it is.
  cut() {
    this.markGap();
    const recent = this.gaps.filter(({ at }) => at > this.used - RATE * LOOK_BACK);
    const gap = recent.reduce((best, item) => (!best || item.length >= best.length ? item : best), null);
    if (!gap) {
      this.send(this.used, this.voiced, this.lastVoice);
      this.buffer = null;
      this.reset();
      return;
    }
    this.send(gap.at, gap.voiced, gap.lastVoice);
    this.buffer.copyWithin(0, gap.at, this.used);
    this.used -= gap.at;
    this.voiced -= gap.voiced;
    this.firstVoice = this.voiced ? gap.nextVoice : 0;
    this.gaps = this.gaps.filter(({ at }) => at > gap.at)
      .map((item) => ({ ...item, at: item.at - gap.at, voiced: item.voiced - gap.voiced }));
  }

  send(length, voiced, lastVoice) {
    if (voiced < RATE * .2) return;
    const samples = this.buffer.slice(0, length);
    this.port.postMessage({ samples, start: this.firstVoice / RATE, end: lastVoice / RATE }, [samples.buffer]);
  }

  append(samples) {
    const length = Math.min(this.buffer.length - this.used, samples.length);
    this.buffer.set(samples.subarray(0, length), this.used);
    this.used += length;
  }
}

registerProcessor('meetintune-capture', MeetInTuneCapture);
