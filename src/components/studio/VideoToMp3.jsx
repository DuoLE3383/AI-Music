import React, { useState } from 'react';
import { mp3Jobs } from '../../services/api';

// Audio Studio's MP4 to MP3: its fields and its result
const MAX_BYTES = 1024 ** 3; // as in backend/video_mp3.py

export const tooLarge = (file) => (file.size > MAX_BYTES ? 'The file is over 1 GB.' : '');

export const Mp3Fields = ({ file, onFile, kbps, onKbps, busy }) => {
  const [kept, setKept] = useState(Boolean(file)); // chosen before another tool was opened
  return (
    <>
      <label className="studio-field">
        Video file
        <input type="file" accept=".mp4,.mov,.mkv,.webm,.m4a" disabled={busy}
          onChange={(e) => { onFile(e.target.files[0] || null); setKept(false); }} />
        <small>{kept && file ? `Using ${file.name}. ` : ''}MP4, MOV, MKV, WEBM or M4A, up to 15 minutes and 1 GB.</small>
      </label>
      <label className="studio-field">
        Quality
        <select value={kbps} disabled={busy} onChange={(e) => onKbps(e.target.value)}>
          <option value="128">128 kbps (small file)</option>
          <option value="192">192 kbps (standard)</option>
          <option value="320">320 kbps (best)</option>
        </select>
      </label>
    </>
  );
};

export const Mp3Result = ({ job, onOpen, setError }) => {
  const url = mp3Jobs.trackUrl(job.id, 'sound');

  const open = async (tool) => {
    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error('gone');
      onOpen(new File([await res.blob()], `${job.name}.mp3`, { type: 'audio/mpeg' }), tool);
    } catch {
      setError('That MP3 is no longer on the server.');
    }
  };

  return (
    <>
      <h2>{job.name}</h2>
      {job.note && <p className="studio-error" role="status">{job.note}</p>}
      <article className="studio-track">
        <header>
          <h3>MP3</h3>
          <a href={url} download>Download MP3</a>
        </header>
        <audio controls preload="metadata" src={url} aria-label="MP3" />
        <div className="studio-next">
          <button type="button" onClick={() => open('separate')}>Open in Music Splitter</button>
          <button type="button" onClick={() => open('clean')}>Open in Voice Clean</button>
        </div>
      </article>
      <p className="studio-note">Download what you want to keep: results are cleared as new jobs come in.</p>
    </>
  );
};
