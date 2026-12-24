import React, { useCallback, useEffect, useRef, useState } from 'react';
import * as mm from '@magenta/music';
import './Keyboard.css';

const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const isBlack = (pitch) => NAMES[pitch % 12].includes('#');
const nameOf = (pitch) => `${NAMES[pitch % 12]}${Math.floor(pitch / 12) - 1}`;
const KEY_COUNT = 25; // two octaves and the C above
const VELOCITY = 100; // the one loudness the sound samples are loaded at
// By position (event.code), so it works with any layout and with a Vietnamese input method switched on
const CODES = ['KeyA', 'KeyW', 'KeyS', 'KeyE', 'KeyD', 'KeyF', 'KeyT', 'KeyG', 'KeyY', 'KeyH', 'KeyU', 'KeyJ',
  'KeyK', 'KeyO', 'KeyL', 'KeyP', 'Semicolon'];
const LETTERS = ['A', 'W', 'S', 'E', 'D', 'F', 'T', 'G', 'Y', 'H', 'U', 'J', 'K', 'O', 'L', 'P', ';'];
const SOUNDS = 'https://storage.googleapis.com/magentadata/js/soundfonts/sgm_plus';

const isTyping = (el) => el instanceof Element && (el.matches('textarea, select, [contenteditable]')
  || (el.matches('input') && !['range', 'checkbox', 'radio', 'file', 'button'].includes(el.type)));

// Plays from the screen, the computer's keys or a MIDI keyboard, and records what is played
const Keyboard = ({ active, instrument, loading, onAdd, onGenerate }) => {
  const [on, setOn] = useState(false);
  const [message, setMessage] = useState('');
  const [low, setLow] = useState(60);
  const [down, setDown] = useState(() => new Set());
  const [recording, setRecording] = useState(false);
  const [take, setTake] = useState([]);
  const playerRef = useRef(null);
  const loadedRef = useRef(new Set());
  const heldRef = useRef(new Map()); // pitch -> { note, start, velocity }
  const recordRef = useRef(null); // { began, notes } while recording

  const isDrum = instrument === 118 || instrument === 128;
  const program = isDrum ? 0 : instrument;

  const load = useCallback(async (pitches) => {
    const id = (pitch) => `${isDrum ? 'drums' : program}/${pitch}`;
    const missing = pitches.filter((p) => p >= 21 && p <= 108 && !loadedRef.current.has(id(p)));
    if (!missing.length) return;
    if (!playerRef.current) playerRef.current = new mm.SoundFontPlayer(SOUNDS);
    await playerRef.current.loadSamples({ notes: missing.map((pitch) => ({ pitch, velocity: VELOCITY, program, isDrum })) });
    missing.forEach((p) => loadedRef.current.add(id(p)));
  }, [program, isDrum]);

  const release = useCallback((pitch) => {
    const held = heldRef.current.get(pitch);
    if (!held) return;
    heldRef.current.delete(pitch);
    setDown(new Set(heldRef.current.keys()));
    if (held.sounding) playerRef.current.playNoteUp(held.note);
    const record = recordRef.current;
    if (record && held.start !== null) {
      record.notes.push({
        pitch, velocity: held.velocity, startTime: held.start,
        endTime: Math.max(held.start + 0.05, (performance.now() - record.began) / 1000),
      });
    }
  }, []);

  const press = useCallback((pitch, velocity = VELOCITY) => {
    if (pitch < 21 || pitch > 108) return;
    release(pitch);
    const held = { note: { pitch, velocity: VELOCITY, program, isDrum }, velocity, start: null, sounding: false };
    const record = recordRef.current;
    if (record) {
      if (record.began === null) record.began = performance.now(); // the first note is the first beat
      held.start = (performance.now() - record.began) / 1000;
    }
    heldRef.current.set(pitch, held);
    setDown(new Set(heldRef.current.keys()));
    load([pitch]).then(() => {
      if (heldRef.current.get(pitch) !== held) return;
      playerRef.current.resumeContext();
      playerRef.current.playNoteDown(held.note);
      held.sounding = true;
    }).catch((e) => {
      console.error('Keyboard sound failed:', e);
      setMessage('The sound of this instrument could not be loaded. Playing is still recorded.');
    });
  }, [load, release, program, isDrum]);

  const releaseAll = useCallback(() => [...heldRef.current.keys()].forEach(release), [release]);

  const listening = on && active;

  useEffect(() => {
    if (!on) return undefined;
    let stale = false;
    setMessage('Loading sounds…');
    load(Array.from({ length: KEY_COUNT }, (_, i) => low + i))
      .then(() => !stale && setMessage(''))
      .catch(() => !stale && setMessage('The sound of this instrument could not be loaded. Playing is still recorded.'));
    return () => { stale = true; };
  }, [on, low, load]);

  useEffect(() => {
    if (!listening) return undefined;
    const pressed = new Map(); // code -> pitch, so a note ends even if the octave moved meanwhile
    const keyDown = (e) => {
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
      if (e.code === 'KeyZ') setLow((l) => Math.max(24, l - 12));
      else if (e.code === 'KeyX') setLow((l) => Math.min(84, l + 12));
      const at = CODES.indexOf(e.code);
      if (at < 0) return;
      e.preventDefault();
      pressed.set(e.code, low + at);
      press(low + at);
    };
    const keyUp = (e) => {
      if (!pressed.has(e.code)) return;
      release(pressed.get(e.code));
      pressed.delete(e.code);
    };
    window.addEventListener('keydown', keyDown);
    window.addEventListener('keyup', keyUp);
    window.addEventListener('blur', releaseAll);
    return () => {
      window.removeEventListener('keydown', keyDown);
      window.removeEventListener('keyup', keyUp);
      window.removeEventListener('blur', releaseAll);
      releaseAll();
    };
  }, [listening, low, press, release, releaseAll]);

  const [midiNames, setMidiNames] = useState([]);
  useEffect(() => {
    if (!listening || !navigator.requestMIDIAccess) return undefined;
    let access = null;
    let stopped = false;
    const onMessage = ({ data: [status, pitch, velocity] }) => {
      const kind = status & 0xf0;
      if (kind === 0x90 && velocity > 0) press(pitch, velocity);
      else if (kind === 0x80 || kind === 0x90) release(pitch);
    };
    const connect = () => {
      const inputs = [...access.inputs.values()];
      inputs.forEach((input) => { input.onmidimessage = onMessage; });
      setMidiNames(inputs.map((input) => input.name));
    };
    navigator.requestMIDIAccess().then((found) => {
      if (stopped) return;
      access = found;
      access.onstatechange = connect;
      connect();
    }).catch(() => { /* not allowed: the screen and the computer's keys still work */ });
    return () => {
      stopped = true;
      if (!access) return;
      access.onstatechange = null;
      access.inputs.forEach((input) => { input.onmidimessage = null; });
    };
  }, [listening, press, release]);

  const record = () => {
    if (recording) {
      releaseAll();
      setTake(recordRef.current.notes.sort((a, b) => a.startTime - b.startTime));
      recordRef.current = null;
    } else {
      setTake([]);
      recordRef.current = { began: null, notes: [] };
    }
    setRecording(!recording);
  };

  const turnOff = () => {
    if (recording) record();
    releaseAll();
    setOn(false);
    setMessage('');
    setMidiNames([]);
  };

  if (!on) {
    return (
      <section className="keyboard">
        <button type="button" className="keyboard-btn" onClick={() => setOn(true)}>Open keyboard</button>
        <span className="keyboard-hint">Play a tune and let the model continue it.</span>
      </section>
    );
  }

  const pitches = Array.from({ length: KEY_COUNT }, (_, i) => low + i);
  const whites = pitches.filter((p) => !isBlack(p));

  return (
    <section className="keyboard" aria-label="Keyboard">
      <div className="keyboard-bar">
        <button type="button" className={`keyboard-btn ${recording ? 'recording' : ''}`} aria-pressed={recording} onClick={record}>
          {recording ? 'Stop recording' : 'Record'}
        </button>
        <button type="button" className="keyboard-btn primary" disabled={!take.length || loading || isDrum} onClick={() => onGenerate(take)}>
          Generate from my tune
        </button>
        <button type="button" className="keyboard-btn" disabled={!take.length || loading} onClick={() => onAdd(take)}>Add to editor</button>
        <span className="keyboard-octave">
          <button type="button" className="keyboard-btn" aria-label="Octave down" disabled={low <= 24} onClick={() => setLow(low - 12)}>−</button>
          {nameOf(low)}–{nameOf(low + KEY_COUNT - 1)}
          <button type="button" className="keyboard-btn" aria-label="Octave up" disabled={low >= 84} onClick={() => setLow(low + 12)}>+</button>
        </span>
        <button type="button" className="keyboard-btn" onClick={turnOff}>Close</button>
      </div>

      <div className="keyboard-keys">
        {pitches.map((pitch, i) => {
          const before = whites.filter((w) => w < pitch).length;
          const width = 100 / whites.length;
          return (
            <button
              key={pitch}
              type="button"
              tabIndex={-1}
              aria-label={nameOf(pitch)}
              className={`keyboard-key ${isBlack(pitch) ? 'black' : 'white'} ${down.has(pitch) ? 'down' : ''}`}
              style={isBlack(pitch) ? { left: `${(before - 0.3) * width}%`, width: `${0.6 * width}%` }
                : { left: `${before * width}%`, width: `${width}%` }}
              onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); press(pitch); }}
              onPointerUp={() => release(pitch)}
              onPointerCancel={() => release(pitch)}
              onContextMenu={(e) => e.preventDefault()}
            >
              <span>{LETTERS[i] || ''}</span>
            </button>
          );
        })}
      </div>

      <p className="keyboard-hint" role="status">
        {message || (recording ? 'Recording: time starts at your first note.'
          : take.length ? `${take.length} notes recorded. The model keeps your first two bars and writes on from them.`
            : 'Use the mouse or the letters on the keys. Z and X change octave.')}
        {midiNames.length > 0 && ` MIDI: ${midiNames.join(', ')}.`}
      </p>
    </section>
  );
};

export default Keyboard;
