import * as mm from '@magenta/music';

// Google Magenta's MusicVAE (mel_2bar_small), run in the browser: it writes melodies two bars at a time.
const STEPS_PER_BAR = 16;
const CLIP_STEPS = 2 * STEPS_PER_BAR;
const LOWEST = 21; // the notes the model can read
const HIGHEST = 108;
const BARS = { intro: 8, verse: 16, chorus: 16, bridge: 8, outro: 8, hook: 4 }; // as in backend/music_engine.py

const ready = async (model) => {
  if (!model.initialized) await model.initialize();
};

const stepsOf = (clip) => clip.notes.map((n) => ({
  pitch: n.pitch,
  start: n.quantizedStartStep || 0,
  length: Math.max(1, n.quantizedEndStep - (n.quantizedStartStep || 0)),
}));

// The model writes in any register: move a note by octaves to C4-B5, above the bass line
const intoLeadRegister = (pitch) => {
  let p = pitch;
  while (p < 60) p += 12;
  while (p > 83) p -= 12;
  return p;
};

// A melody for the whole section, as { pitch, start, length } in sixteenth notes
export const writeMelody = async (model, { structure, length, temperature }) => {
  await ready(model);
  const clips = await model.sample((BARS[structure] || length) / 2, temperature);
  return clips.flatMap((clip, i) => stepsOf(clip).map((n) => ({
    ...n, start: n.start + i * CLIP_STEPS, pitch: intoLeadRegister(n.pitch),
  })));
};

const partKey = (n) => `${n.instrument || 0}/${n.program || 0}`;

// The part that carries the tune: the highest one on average, drums and bass aside
const leadPart = (notes) => {
  const parts = {};
  notes.filter((n) => !n.isDrum && !(n.program >= 32 && n.program < 40))
    .forEach((n) => { (parts[partKey(n)] ||= []).push(n); });
  const height = (part) => part.reduce((sum, n) => sum + n.pitch, 0) / part.length;
  return Object.values(parts).sort((a, b) => height(b) - height(a))[0];
};

// Rewrites the tune with the model, close to the original, and leaves every other part alone
export const varyMelody = async (model, notes, { qpm, temperature }) => {
  const lead = leadPart(notes);
  if (!lead) throw new Error('No melody found in this file');
  await ready(model);
  const step = 60 / qpm / 4;
  const clips = {};
  lead.forEach((n) => {
    const at = Math.round((n.startTime || 0) / step);
    const clip = (clips[Math.floor(at / CLIP_STEPS)] ||= {});
    const start = at % CLIP_STEPS;
    // one note at a time: the model reads a single line, so a chord gives its top note
    if (!clip[start] || clip[start].pitch < n.pitch) {
      clip[start] = { pitch: n.pitch, start, end: Math.min(CLIP_STEPS, start + Math.max(1, Math.round((n.endTime - (n.startTime || 0)) / step))) };
    }
  });
  const similarity = Math.min(0.95, Math.max(0.4, 1 - temperature * 0.3));
  const written = [];
  for (const [index, found] of Object.entries(clips)) {
    const line = Object.values(found).sort((a, b) => a.start - b.start);
    const input = {
      quantizationInfo: { stepsPerQuarter: 4 },
      totalQuantizedSteps: CLIP_STEPS,
      notes: line.map((n, i) => ({
        pitch: Math.min(HIGHEST, Math.max(LOWEST, n.pitch)),
        quantizedStartStep: n.start,
        quantizedEndStep: Math.min(n.end, line[i + 1]?.start ?? CLIP_STEPS),
      })),
    };
    // eslint-disable-next-line no-await-in-loop -- one at a time, or the browser runs out of memory on long files
    const [made] = await model.similar(input, 1, similarity, Math.min(1, temperature));
    stepsOf(made).forEach((n) => {
      const startTime = (index * CLIP_STEPS + n.start) * step;
      written.push({ ...lead[0], velocity: 100, pitch: n.pitch, startTime, endTime: startTime + n.length * step });
    });
  }
  if (!written.length) throw new Error('The model wrote no notes');
  const tune = new Set(lead);
  return [...notes.filter((n) => !tune.has(n)), ...written].sort((a, b) => (a.startTime || 0) - (b.startTime || 0));
};
