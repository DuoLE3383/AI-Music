import React, { useEffect, useRef, useState } from 'react';
import { audioTrackUrl, createAudioJob, deleteAudioJob, getAudioJob } from '../../services/api';
import './AudioStudio.css';

const TOOLS = [
  { id: 'separate', name: 'Music Splitter', hint: 'Split a song into vocals and backing track.' },
  { id: 'clean', name: 'Voice Clean', hint: 'Remove background noise from a voice recording.' },
  { id: 'lock', name: 'Voice Lock', hint: 'Keep or mute one speaker, using a short sample of their voice.' },
];
const TRACKS = { vocals: 'Vocals', backing: 'Backing track', voice: 'Voice' };
const POLL_MS = 1000;
const MAX_MISSES = 5; // polls in a row without an answer before giving up

const messageOf = (e) => {
  const detail = e.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  return e.response ? `The server answered with an error (${e.response.status}).`
    : 'The server cannot be reached. Is the backend running on port 8000?';
};

const AudioStudio = ({ hidden }) => {
  const [tool, setTool] = useState('separate');
  const [quality, setQuality] = useState('base');
  const [mode, setMode] = useState('keep');
  const [file, setFile] = useState(null);
  const [reference, setReference] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [job, setJob] = useState(null);
  const [error, setError] = useState('');
  const uploadRef = useRef(null);
  const resultsRef = useRef(null);

  const active = job?.status === 'queued' || job?.status === 'running';
  const busy = uploading || active;
  const jobId = job?.id;

  useEffect(() => {
    if (!active) return undefined;
    let stopped = false;
    let misses = 0;
    let timer;
    const poll = async () => {
      try {
        const { data } = await getAudioJob(jobId);
        if (stopped) return;
        misses = 0;
        setJob(data);
        if (data.status === 'failed') setError(`Processing failed: ${data.error}`);
      } catch (e) {
        if (stopped) return;
        misses += 1;
        if (e.response || misses >= MAX_MISSES) {
          setError(messageOf(e));
          setJob(null);
          return;
        }
      }
      timer = setTimeout(poll, POLL_MS);
    };
    timer = setTimeout(poll, POLL_MS);
    return () => { stopped = true; clearTimeout(timer); };
  }, [active, jobId]);

  useEffect(() => () => uploadRef.current?.abort(), []);

  // Do not leave a track playing in a view that can no longer be seen
  useEffect(() => {
    if (hidden) resultsRef.current?.querySelectorAll('audio').forEach((a) => a.pause());
  }, [hidden]);

  const run = async (event) => {
    event.preventDefault();
    const body = new FormData();
    body.append('file', file);
    body.append('tool', tool);
    body.append('quality', tool === 'lock' ? 'base' : quality);
    if (tool === 'lock') {
      body.append('mode', mode);
      body.append('reference', reference);
    }
    setError('');
    setJob(null);
    setUploading(true);
    uploadRef.current = new AbortController();
    try {
      const { data } = await createAudioJob(body, undefined, uploadRef.current.signal);
      setJob(data);
    } catch (e) {
      if (e.code !== 'ERR_CANCELED') setError(messageOf(e));
    } finally {
      setUploading(false);
    }
  };

  const cancel = async () => {
    if (uploading) {
      uploadRef.current?.abort();
      return;
    }
    setJob(null);
    try {
      await deleteAudioJob(jobId);
    } catch (e) {
      if (e.response?.status !== 404) setError(messageOf(e));
    }
  };

  const ready = file && (tool !== 'lock' || reference);
  const percent = Math.round((job?.progress || 0) * 100);
  const stage = uploading ? 'Uploading…'
    : job?.status === 'queued' ? 'Waiting for the job before it…'
    : percent === 0 ? 'Loading the model (downloaded on first use)…'
    : `Processing… ${percent}%`;

  return (
    <main className="studio" hidden={hidden}>
      <form className="studio-panel" onSubmit={run}>
        <fieldset className="studio-tools" disabled={busy}>
          <legend>Tool</legend>
          {TOOLS.map(({ id, name, hint }) => (
            <label key={id} className={`studio-tool ${tool === id ? 'active' : ''}`}>
              <input type="radio" name="tool" value={id} checked={tool === id} onChange={() => setTool(id)} />
              <span><strong>{name}</strong><small>{hint}</small></span>
            </label>
          ))}
        </fieldset>

        <label className="studio-field">
          Audio file
          <input type="file" accept=".wav,.flac,.mp3,.ogg" disabled={busy}
            onChange={(e) => setFile(e.target.files[0] || null)} />
          <small>WAV, FLAC, MP3 or OGG, up to 15 minutes.</small>
        </label>

        {tool === 'lock' ? (
          <>
            <label className="studio-field">
              Speaker sample
              <input type="file" accept=".wav,.flac,.mp3,.ogg" disabled={busy}
                onChange={(e) => setReference(e.target.files[0] || null)} />
              <small>2 to 5 seconds of that person speaking alone works best.</small>
            </label>
            <label className="studio-field">
              This speaker
              <select value={mode} disabled={busy} onChange={(e) => setMode(e.target.value)}>
                <option value="keep">Keep, remove the others</option>
                <option value="mute">Mute, keep the others</option>
              </select>
            </label>
          </>
        ) : (
          <label className="studio-field">
            Quality
            <select value={quality} disabled={busy} onChange={(e) => setQuality(e.target.value)}>
              <option value="base">Standard</option>
              <option value="pro">High (slower)</option>
            </select>
          </label>
        )}

        <button className="studio-run" type="submit" disabled={!ready || busy}>
          {busy ? 'Working…' : 'Process audio'}
        </button>
        <p className="studio-license">
          Runs on your own server with HarmoChrono. Its model weights are licensed for
          non-commercial use only (CC BY-NC-SA 4.0).
        </p>
      </form>

      <section className="studio-results" ref={resultsRef} aria-live="polite">
        {error && <p className="studio-error" role="alert">{error}</p>}
        {busy && (
          <div className="studio-progress">
            <div>{stage}</div>
            <progress max="100" value={!uploading && percent > 0 ? percent : undefined} aria-label="Progress" />
            <button type="button" onClick={cancel}>Cancel</button>
          </div>
        )}
        {job?.status === 'done' && (
          <>
            <h2>{job.name}</h2>
            {job.tracks.map((track) => (
              <article key={track} className="studio-track">
                <header>
                  <h3>{TRACKS[track] || track}</h3>
                  <a href={audioTrackUrl(job.id, track)} download>Download WAV</a>
                </header>
                <audio controls preload="metadata" src={audioTrackUrl(job.id, track)}
                  aria-label={TRACKS[track] || track} />
              </article>
            ))}
            <p className="studio-note">Download what you want to keep: results are cleared as new jobs come in.</p>
          </>
        )}
        {!busy && !error && job?.status !== 'done' && (
          <div className="studio-empty">
            <h2>No audio yet</h2>
            <p>Choose a tool and a file, then process it. The finished tracks appear here.</p>
          </div>
        )}
      </section>
    </main>
  );
};

export default AudioStudio;
