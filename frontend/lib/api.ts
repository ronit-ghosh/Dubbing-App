export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API + path, {
      method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
      headers: opts.body !== undefined ? { "Content-Type": "application/json" } : {},
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, `Can't reach the dubbing server at ${API}. Is the backend running?`);
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

/** PUT a file to a pre-signed URL with progress. */
export function uploadFile(url: string, file: File, onProgress: (pct: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress((e.loaded / e.total) * 100);
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`Upload failed (${xhr.status})`)));
    xhr.onerror = () => reject(new Error("Upload failed: network error"));
    xhr.send(file);
  });
}

export type Lang = { code: string; name: string };
export type Config = { languages: Lang[]; max_upload_bytes: number; max_duration_s?: number };

export type JobSummary = { id: number; target_lang: string; lang_name: string; status: string; stage: string; progress_pct: number };

export type Job = JobSummary & {
  video_id: number;
  error: string;
  translator: string;
  tts_provider: string;
  timing_fit_pct: number;
  processing_s: number | null;
  video_url: string | null;
  vtt_url: string | null;
  download_video_url: string | null;
  download_audio_url: string | null;
  srt_url: string | null;
};

export type Video = {
  id: number;
  title: string;
  status: string;
  stage: string;
  error: string;
  duration_s: number;
  source_lang: string;
  source_lang_name: string;
  created_at: string;
  size_bytes: number;
  jobs: JobSummary[];
};

export type VideoDetail = Omit<Video, "jobs"> & { original_url: string | null; jobs: Job[] };
