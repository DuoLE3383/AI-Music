import { useEffect, useRef, useState } from 'react';

const POLL_MS = 1000;
const MAX_MISSES = 5; // polls in a row without an answer before giving up

export const messageOf = (e) => {
  const detail = e.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  return e.response ? `The server answered with an error (${e.response.status}).`
    : 'The server cannot be reached. Is the backend running on port 3940?';
};

// One background job on the server: send it, follow it, cancel it. `api` is a jobsApi() of services/api.
const useJob = (api) => {
  const [uploading, setUploading] = useState(false);
  const [job, setJob] = useState(null);
  const [error, setError] = useState('');
  const uploadRef = useRef(null);

  const active = job?.status === 'queued' || job?.status === 'running';
  const jobId = job?.id;

  useEffect(() => {
    if (!active) return undefined;
    let stopped = false;
    let misses = 0;
    let timer;
    const poll = async () => {
      try {
        const { data } = await api.get(jobId);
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
  }, [active, jobId, api]);

  useEffect(() => () => uploadRef.current?.abort(), []);

  const start = async (formData) => {
    setError('');
    setJob(null);
    setUploading(true);
    uploadRef.current = new AbortController();
    try {
      const { data } = await api.create(formData, uploadRef.current.signal);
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
      await api.remove(jobId);
    } catch (e) {
      if (e.response?.status !== 404) setError(messageOf(e));
    }
  };

  return { job, error, setError, uploading, busy: uploading || active, start, cancel };
};

export default useJob;
