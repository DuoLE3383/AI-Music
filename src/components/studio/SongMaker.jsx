import React, { useEffect, useRef, useState } from 'react';
import useJob, { messageOf } from '../../hooks/useJob';
import { getSongEngine, songJobs } from '../../services/api';
import './AudioStudio.css';

const TASKS = [
  { id: 'create', name: 'New song', hint: 'Make a song from a description.' },
  { id: 'remix', name: 'Remix', hint: 'Turn a song into another style.' },
  { id: 'repair', name: 'Redo a section', hint: 'Make a few seconds again, keep the rest.' },
  { id: 'extend', name: 'Extend', hint: 'Continue a song past its end.' },
  { id: 'analyse', name: 'Analyse', hint: 'Find the tempo, key, style and lyrics.' },
];
const STYLES = {
  'Festival EDM': [128, 'Festival EDM, big room, huge supersaw lead, punchy sidechained kick, long build-up with snare roll and risers, explosive drop'],
  'Deep House': [122, 'Deep house, warm analog bassline, four on the floor kick, shuffled hi-hats, soft Rhodes chords, smooth late-night groove'],
  'Tech House': [126, 'Tech house, rolling groovy bassline, tight punchy drums, percussive loops, minimal stabs, club energy'],
  'Uplifting Trance': [138, 'Uplifting trance, euphoric supersaw lead, rolling offbeat bass, wide pads, emotional breakdown, soaring climax'],
  'Progressive Trance': [132, 'Progressive trance, hypnotic arpeggios, deep driving bass, evolving pads, slow build, atmospheric'],
  'Psytrance': [145, 'Psytrance, galloping sixteenth-note bassline, acid squelches, psychedelic effects, relentless driving kick'],
};
const NOTES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const KEYS = NOTES.flatMap((n) => [`${n} minor`, `${n} major`]);
const FACTS = { bpm: 'Tempo (BPM)', key: 'Key', time: 'Beats per bar', language: 'Language', caption: 'Style', lyrics: 'Lyrics' };
const ENGINE_POLL_MS = 5000;

const nameOf = (track) => track.replace('version-', 'Version ');
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

const Elapsed = () => {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const began = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  return <span aria-hidden="true"> {clock(seconds)}</span>;
};

const SongMaker = ({ hidden, onSplit }) => {
  const [task, setTask] = useState('create');
  const [caption, setCaption] = useState('');
  const [instrumental, setInstrumental] = useState(true);
  const [lyrics, setLyrics] = useState('');
  const [bpm, setBpm] = useState('');
  const [key, setKey] = useState('');
  const [duration, setDuration] = useState('60');
  const [variations, setVariations] = useState('1');
  const [strength, setStrength] = useState(0.5);
  const [start, setStart] = useState('0');
  const [end, setEnd] = useState('10');
  const [extra, setExtra] = useState('30');
  const [file, setFile] = useState(null);
  const [picked, setPicked] = useState(false); // the source is one of our own results
  const [engine, setEngine] = useState(null);
  const { job, error, setError, uploading, busy, start: send, cancel } = useJob(songJobs);
  const resultsRef = useRef(null);
  const inputRef = useRef(null);

  const usable = engine?.online && engine.ready;

  // Look for the engine while this view is open, so the page follows when it is started
  useEffect(() => {
    if (hidden || usable) return undefined;
    let stopped = false;
    let timer;
    const look = async () => {
      let found = null;
      try { found = (await getSongEngine()).data; } catch (e) { found = { online: false, unreachable: messageOf(e) }; }
      if (stopped) return;
      setEngine(found);
      timer = setTimeout(look, ENGINE_POLL_MS);
    };
    look();
    return () => { stopped = true; clearTimeout(timer); };
  }, [hidden, usable]);

  useEffect(() => {
    if (hidden) resultsRef.current?.querySelectorAll('audio').forEach((a) => a.pause());
  }, [hidden]);

  const run = (event) => {
    event.preventDefault();
    const body = new FormData();
    body.append('request', JSON.stringify({
      task, caption, lyrics, instrumental, key, strength,
      bpm: Number(bpm) || 0,
      duration: Number(duration),
      variations: task === 'analyse' ? 1 : Number(variations),
      start: Number(start),
      end: Number(end),
      extra: Number(extra),
    }));
    if (task !== 'create') body.append('file', file);
    send(body);
  };

  const fetchTrack = async (track) => {
    try {
      const res = await fetch(songJobs.trackUrl(job.id, track));
      if (!res.ok) throw new Error('gone');
      return new File([await res.blob()], `${job.name} ${nameOf(track)}.wav`, { type: 'audio/wav' });
    } catch {
      setError('That version is no longer on the server.');
      return null;
    }
  };

  const reuse = async (track) => {
    const song = await fetchTrack(track);
    if (!song) return;
    if (inputRef.current) inputRef.current.value = '';
    setFile(song);
    setPicked(true);
    setTask((now) => (now === 'create' ? 'remix' : now));
  };

  const split = async (track) => {
    const song = await fetchTrack(track);
    if (song) onSplit(song);
  };

  const needsWords = task !== 'analyse';
  const ready = usable && (task === 'create' || file) && (!needsWords || caption.trim())
    && (task !== 'analyse' || engine.writer);
  const info = Object.entries(FACTS).filter(([id]) => job?.info?.[id]);

  return (
    <main className="studio" hidden={hidden}>
      <form className="studio-panel" onSubmit={run}>
        <fieldset className="studio-tools" disabled={busy}>
          <legend>What to do</legend>
          {TASKS.map(({ id, name, hint }) => (
            <label key={id} className={`studio-tool ${task === id ? 'active' : ''}`}>
              <input type="radio" name="task" value={id} checked={task === id} onChange={() => setTask(id)} />
              <span><strong>{name}</strong><small>{hint}</small></span>
            </label>
          ))}
        </fieldset>

        {task !== 'create' && (
          <label className="studio-field">
            Song
            <input ref={inputRef} type="file" accept=".wav,.flac,.mp3,.ogg" disabled={busy}
              onChange={(e) => { setFile(e.target.files[0] || null); setPicked(false); }} />
            <small>{picked ? `Using ${file.name}. ` : ''}WAV, FLAC, MP3 or OGG, up to 10 minutes.</small>
          </label>
        )}

        {task === 'remix' && (
          <label className="studio-field">
            Closeness to the original: {Math.round(strength * 100)}%
            <input type="range" min="0" max="1" step="0.05" value={strength} disabled={busy}
              onChange={(e) => setStrength(Number(e.target.value))} />
          </label>
        )}
        {task === 'repair' && (
          <div className="studio-row">
            <label className="studio-field">From (seconds)
              <input type="number" min="0" step="0.1" required value={start} disabled={busy} onChange={(e) => setStart(e.target.value)} />
            </label>
            <label className="studio-field">To (seconds)
              <input type="number" min="0" step="0.1" required value={end} disabled={busy} onChange={(e) => setEnd(e.target.value)} />
            </label>
          </div>
        )}
        {task === 'extend' && (
          <label className="studio-field">Add (seconds)
            <input type="number" min="5" max="240" required value={extra} disabled={busy} onChange={(e) => setExtra(e.target.value)} />
          </label>
        )}

        {needsWords && (
          <>
            <fieldset className="studio-chips" disabled={busy}>
              <legend>Style starter</legend>
              {Object.entries(STYLES).map(([name, [tempo, text]]) => (
                <button key={name} type="button" onClick={() => { setCaption(text); setBpm(String(tempo)); }}>{name}</button>
              ))}
            </fieldset>
            <label className="studio-field">
              Sound
              <textarea rows="4" maxLength="2000" value={caption} disabled={busy}
                placeholder="Genre, instruments, mood, energy" onChange={(e) => setCaption(e.target.value)} />
            </label>
            <div className="studio-row">
              <label className="studio-field">BPM
                <input type="number" min="30" max="300" placeholder="Auto" value={bpm} disabled={busy} onChange={(e) => setBpm(e.target.value)} />
              </label>
              <label className="studio-field">Key
                <select value={key} disabled={busy} onChange={(e) => setKey(e.target.value)}>
                  <option value="">Auto</option>
                  {KEYS.map((k) => <option key={k}>{k}</option>)}
                </select>
              </label>
            </div>
            <div className="studio-row">
              {task === 'create' && (
                <label className="studio-field">Length (seconds)
                  <input type="number" min="10" max="600" required value={duration} disabled={busy} onChange={(e) => setDuration(e.target.value)} />
                </label>
              )}
              <label className="studio-field">Versions
                <select value={variations} disabled={busy} onChange={(e) => setVariations(e.target.value)}>
                  {[1, 2, 3, 4].map((n) => <option key={n}>{n}</option>)}
                </select>
              </label>
            </div>
            <label className="studio-check">
              <input type="checkbox" checked={instrumental} disabled={busy} onChange={(e) => setInstrumental(e.target.checked)} />
              Instrumental, no vocals
            </label>
            {!instrumental && (
              <label className="studio-field">
                Lyrics
                <textarea rows="6" maxLength="8000" value={lyrics} disabled={busy}
                  placeholder={'[Verse]\n…\n[Chorus]\n…'} onChange={(e) => setLyrics(e.target.value)} />
                {task === 'create' && engine?.writer && <small>Leave empty to let the model write them.</small>}
              </label>
            )}
          </>
        )}

        <button className="studio-run" type="submit" disabled={!ready || busy}>
          {busy ? 'Working…' : TASKS.find((t) => t.id === task).name}
        </button>
        <p className="studio-license">Runs on your own computer with ACE-Step 1.5.</p>
      </form>

      <section className="studio-results" ref={resultsRef} aria-live="polite">
        {engine && !usable && (
          <p className="studio-error" role="status">
            {engine.unreachable || (engine.online
              ? 'ACE-Step is running but a model file is missing. It needs a DiT, a text encoder and a VAE.'
              : 'ACE-Step is not running. Start ace-server and this page connects by itself (see the README).')}
          </p>
        )}
        {usable && task === 'analyse' && !engine.writer && (
          <p className="studio-error" role="status">Analysing needs ACE-Step’s language model (acestep-5Hz-lm).</p>
        )}
        {error && <p className="studio-error" role="alert">{error}</p>}
        {busy && (
          <div className="studio-progress">
            <div>
              {uploading ? 'Uploading…' : job?.status === 'queued' ? 'Waiting for the job before it…'
                : 'ACE-Step is working…'}
              <Elapsed key={job?.status || 'upload'} />
            </div>
            <progress aria-label="Progress" />
            <button type="button" onClick={cancel}>Cancel</button>
          </div>
        )}
        {job?.status === 'done' && (
          <>
            <h2>{job.tool === 'create' ? 'New song' : job.name}</h2>
            {info.length > 0 && (
              <dl className="studio-facts">
                {info.map(([id, label]) => <div key={id}><dt>{label}</dt><dd>{job.info[id]}</dd></div>)}
              </dl>
            )}
            {job.tracks.map((track) => (
              <article key={track} className="studio-track">
                <header>
                  <h3>{nameOf(track)}</h3>
                  <a href={songJobs.trackUrl(job.id, track)} download>Download WAV</a>
                </header>
                <audio controls preload="metadata" src={songJobs.trackUrl(job.id, track)} aria-label={nameOf(track)} />
                <div className="studio-next">
                  <button type="button" onClick={() => reuse(track)}>Work on this version</button>
                  <button type="button" onClick={() => split(track)}>Split vocals and backing</button>
                </div>
              </article>
            ))}
            {job.tracks.length > 0 && (
              <p className="studio-note">
                Download what you want to keep: results are cleared as new jobs come in. Splitting uses
                HarmoChrono, whose results are for non-commercial use only.
              </p>
            )}
          </>
        )}
        {!busy && !error && usable && job?.status !== 'done' && (
          <div className="studio-empty">
            <h2>No song yet</h2>
            <p>Pick a style starter or describe the sound, then make it. The versions appear here.</p>
          </div>
        )}
      </section>
    </main>
  );
};

export default SongMaker;
