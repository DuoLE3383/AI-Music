import React, { useEffect, useRef, useState } from 'react';
import useJob from '../../hooks/useJob';
import { audioJobs, mp3Jobs } from '../../services/api';
import { Mp3Fields, Mp3Result, tooLarge } from './VideoToMp3';
import './AudioStudio.css';

const TOOLS = [
  { id: 'separate', name: 'Music Splitter', hint: 'Split a song into vocals and backing track.' },
  { id: 'clean', name: 'Voice Clean', hint: 'Remove background noise from a voice recording.' },
  { id: 'lock', name: 'Voice Lock', hint: 'Keep or mute one speaker, using a short sample of their voice.' },
  { id: 'mp3', name: 'MP4 to MP3', hint: 'Save the sound of a video as an MP3 file.' },
];
const TRACKS = { vocals: 'Vocals', backing: 'Backing track', voice: 'Voice' };

const AudioStudio = ({ hidden, incoming }) => {
  const [tool, setTool] = useState('separate');
  const [quality, setQuality] = useState('base');
  const [mode, setMode] = useState('keep');
  const [file, setFile] = useState(null);
  const [given, setGiven] = useState(false); // the file did not come from the file field on screen
  const [video, setVideo] = useState(null);
  const [kbps, setKbps] = useState('192');
  const [reference, setReference] = useState(null);
  const audioJob = useJob(audioJobs);
  const mp3Job = useJob(mp3Jobs);
  const converting = tool === 'mp3';
  const { job, error, setError, uploading, busy, start, cancel } = converting ? mp3Job : audioJob;
  const resultsRef = useRef(null);

  // A song sent over from Song Maker, ready to be split
  useEffect(() => {
    if (!incoming) return;
    setTool('separate');
    setFile(incoming);
    setGiven(true);
  }, [incoming]);

  // Do not leave a track playing in a view that can no longer be seen
  useEffect(() => {
    if (hidden) resultsRef.current?.querySelectorAll('audio').forEach((a) => a.pause());
  }, [hidden]);

  const choose = (id) => {
    if (id === 'mp3') setGiven(true); // the file field goes away, but its file is kept
    setTool(id);
  };

  const open = (song, id) => {
    setFile(song);
    setGiven(true);
    setTool(id);
  };

  const run = (event) => {
    event.preventDefault();
    const body = new FormData();
    if (converting) {
      if (tooLarge(video)) {
        setError(tooLarge(video));
        return;
      }
      body.append('file', video);
      body.append('kbps', kbps);
      start(body);
      return;
    }
    body.append('file', file);
    body.append('tool', tool);
    body.append('quality', tool === 'lock' ? 'base' : quality);
    if (tool === 'lock') {
      body.append('mode', mode);
      body.append('reference', reference);
    }
    start(body);
  };

  const ready = converting ? video : file && (tool !== 'lock' || reference);
  const percent = Math.round((job?.progress || 0) * 100);
  const stage = uploading ? 'Uploading…'
    : job?.status === 'queued' ? 'Waiting for the job before it…'
    : job?.waiting_for_card ? 'Waiting for the graphics card: Song Maker is using it…'
    : converting ? `Converting…${percent ? ` ${percent}%` : ''}`
    : percent === 0 ? 'Loading the model (downloaded on first use)…'
    : `Processing… ${percent}%`;

  return (
    <main className="studio" hidden={hidden}>
      <form className="studio-panel" onSubmit={run}>
        <fieldset className="studio-tools" disabled={busy}>
          <legend>Tool</legend>
          {TOOLS.map(({ id, name, hint }) => (
            <label key={id} className={`studio-tool ${tool === id ? 'active' : ''}`}>
              <input type="radio" name="tool" value={id} checked={tool === id} onChange={() => choose(id)} />
              <span><strong>{name}</strong><small>{hint}</small></span>
            </label>
          ))}
        </fieldset>

        {converting ? (
          <Mp3Fields file={video} onFile={setVideo} kbps={kbps} onKbps={setKbps} busy={busy} />
        ) : (
          <label className="studio-field">
            Audio file
            <input type="file" accept=".wav,.flac,.mp3,.ogg" disabled={busy}
              onChange={(e) => { setFile(e.target.files[0] || null); setGiven(false); }} />
            <small>{given && file ? `Using ${file.name}. ` : ''}WAV, FLAC, MP3 or OGG, up to 15 minutes.</small>
          </label>
        )}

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
        ) : !converting && (
          <label className="studio-field">
            Quality
            <select value={quality} disabled={busy} onChange={(e) => setQuality(e.target.value)}>
              <option value="base">Standard</option>
              <option value="pro">High (slower)</option>
            </select>
          </label>
        )}

        <button className="studio-run" type="submit" disabled={!ready || busy}>
          {busy ? 'Working…' : converting ? 'Make MP3' : 'Process audio'}
        </button>
        <p className="studio-license">
          {converting ? 'Runs on your own computer with ffmpeg.'
            : 'Runs on your own server with HarmoChrono. Its model weights are licensed for non-commercial use only (CC BY-NC-SA 4.0).'}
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
        {converting && job?.status === 'done' && <Mp3Result job={job} onOpen={open} setError={setError} />}
        {!converting && job?.status === 'done' && (
          <>
            <h2>{job.name}</h2>
            {job.tracks.map((track) => (
              <article key={track} className="studio-track">
                <header>
                  <h3>{TRACKS[track] || track}</h3>
                  <a href={audioJobs.trackUrl(job.id, track)} download>Download WAV</a>
                </header>
                <audio controls preload="metadata" src={audioJobs.trackUrl(job.id, track)}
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
