import axios from "axios";

const API = axios.create({
  baseURL: "http://localhost:3940/api",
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

// Audio Studio and Song Maker: jobs run in the background on the server
const jobsApi = (path, type = "wav") => ({
  create: (formData, signal) => API.post(`${path}/jobs`, formData, { signal }),
  get: (id) => API.get(`${path}/jobs/${id}`),
  remove: (id) => API.delete(`${path}/jobs/${id}`),
  trackUrl: (id, track) => `${API.defaults.baseURL}${path}/jobs/${id}/${track}.${type}`,
});

export const audioJobs = jobsApi("/audio"); // HarmoChrono
export const songJobs = jobsApi("/songs"); // ACE-Step
export const mp3Jobs = jobsApi("/mp3", "mp3"); // ffmpeg

export const getSongEngine = () => API.get("/songs/engine");
export const startSongEngine = () => API.put("/songs/engine");
export const stopSongEngine = () => API.delete("/songs/engine");
