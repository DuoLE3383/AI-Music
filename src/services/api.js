import axios from "axios";

const API = axios.create({
  baseURL: "http://localhost:8000/api",
});

export const generateMusic = (payload, onProgress, signal) =>
  API.post("/generate", payload, {
    responseType: "blob",
    signal,
    onDownloadProgress: onProgress,
  });

export const remixMusic = (formData, params, onProgress, signal) =>
  API.post(`/remix`, formData, {
    params,
    responseType: "blob",
    signal,
    onUploadProgress: onProgress,
  });

// Audio Studio (HarmoChrono): jobs run in the background on the server
export const createAudioJob = (formData, onProgress, signal) =>
  API.post("/audio/jobs", formData, { signal, onUploadProgress: onProgress });

export const getAudioJob = (id) => API.get(`/audio/jobs/${id}`);

export const deleteAudioJob = (id) => API.delete(`/audio/jobs/${id}`);

export const audioTrackUrl = (id, track) =>
  `${API.defaults.baseURL}/audio/jobs/${id}/${track}.wav`;
