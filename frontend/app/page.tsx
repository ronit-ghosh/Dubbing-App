"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, Config, uploadFile, Video } from "@/lib/api";
import { fmtBytes, fmtDate, fmtDuration } from "@/lib/format";
import { Film, Languages, Spinner, Upload } from "@/components/icons";
import { Button, Card, ErrorNote, inputCls, Progress, StatusPill } from "@/components/ui";

const DEFAULT_TARGETS = ["hi", "es"];

export default function Home() {
  const [config, setConfig] = useState<Config | null>(null);
  const [videos, setVideos] = useState<Video[] | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api<Config>("/config").then(setConfig).catch((e) => setErr(e.message));
    let stop = false;
    const load = () => api<Video[]>("/videos").then((v) => !stop && setVideos(v)).catch((e) => setErr(e.message));
    load();
    const t = setInterval(load, 3000);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, []);

  return (
    <div className="space-y-14">
      <section className="grid items-start gap-10 lg:grid-cols-[1fr_1.15fr]">
        <div className="pt-2 lg:pt-8">
          <p className="inline-flex items-center gap-2 rounded-full bg-card px-3 py-1 text-xs font-medium text-primary ring-1 ring-border">
            <Languages className="h-3.5 w-3.5" /> {config ? config.languages.length : 13} languages · free &amp; local
          </p>
          <h1 className="mt-4 text-4xl font-semibold leading-tight tracking-tight text-balance sm:text-5xl">
            Dub any video into <span className="bg-gradient-to-r from-primary to-accent bg-clip-text text-transparent">another language</span>
          </h1>
          <p className="mt-4 max-w-md text-base text-muted-foreground text-pretty">
            Upload a video, pick languages, and get a voiced version with matching subtitles. Each line is timed to the
            original speaker.
          </p>
          <ol className="mt-8 space-y-3 text-sm text-muted-foreground">
            {["Transcribe the speech", "Translate line by line", "Voice and time each line", "Mix it back over the video"].map((s, i) => (
              <li key={s} className="flex items-center gap-3">
                <span className="grid h-6 w-6 place-items-center rounded-full bg-card text-xs font-semibold text-primary ring-1 ring-border">{i + 1}</span>
                {s}
              </li>
            ))}
          </ol>
        </div>
        <UploadCard config={config} />
      </section>

      <section aria-labelledby="library">
        <div className="mb-4 flex items-baseline justify-between">
          <h2 id="library" className="text-lg font-semibold tracking-tight">Your videos</h2>
          {videos && videos.length > 0 && <span className="text-sm text-muted-foreground">{videos.length} total</span>}
        </div>
        {err && <ErrorNote>{err}</ErrorNote>}
        {videos === null && !err && (
          <div className="grid gap-3 sm:grid-cols-2">
            {[0, 1].map((i) => <div key={i} className="h-28 animate-pulse rounded-2xl bg-card/70 ring-1 ring-border/50" />)}
          </div>
        )}
        {videos?.length === 0 && (
          <Card className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <Film className="h-8 w-8 text-secondary" />
            <p className="font-medium">No videos yet</p>
            <p className="text-sm text-muted-foreground">Dubbed videos show up here.</p>
          </Card>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {videos?.map((v) => (
            <Link
              key={v.id}
              href={`/videos/${v.id}`}
              className="group rounded-2xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <Card className="h-full p-5 transition-shadow duration-200 group-hover:shadow-md group-hover:ring-secondary">
                <div className="flex items-start gap-3">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-muted text-primary">
                    <Film className="h-5 w-5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <h3 className="truncate font-medium">{v.title}</h3>
                    <p className="text-xs text-muted-foreground">
                      {v.source_lang_name} · {fmtDuration(v.duration_s)} · {fmtDate(v.created_at)}
                    </p>
                  </div>
                </div>
                {v.status === "failed" && <p className="mt-3 line-clamp-2 text-sm text-destructive">{v.error}</p>}
                <ul className="mt-4 flex flex-wrap gap-2">
                  {v.jobs.map((j) => (
                    <li key={j.id} className="flex items-center gap-2 rounded-lg bg-background px-2.5 py-1.5 text-sm">
                      <span className="font-medium">{j.lang_name}</span>
                      <StatusPill status={j.status} stage={j.stage} />
                    </li>
                  ))}
                </ul>
              </Card>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

function UploadCard({ config }: { config: Config | null }) {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [source, setSource] = useState("en");
  const [targets, setTargets] = useState<string[]>(DEFAULT_TARGETS);
  const [pct, setPct] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState(false);
  const max = config?.max_upload_bytes ?? 2 * 1024 ** 3;
  const langs = config?.languages ?? [];
  const chosen = targets.filter((t) => t !== source);

  function choose(f: File | undefined) {
    setErr("");
    if (!f) return;
    if (!/\.(mp4|mov|m4v)$/i.test(f.name)) return setErr("Please choose an MP4 or MOV file.");
    if (f.size > max) return setErr(`That file is ${fmtBytes(f.size)}. The limit is ${fmtBytes(max)}.`);
    setFile(f);
    setTitle(f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "));
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setErr("");
    try {
      setPct(0);
      const { video, upload } = await api<{ video: Video; upload: { url: string } }>("/videos", {
        body: { title: title || file.name, filename: file.name, size_bytes: file.size, source_lang: source },
      });
      await uploadFile(upload.url, file, setPct);
      await api(`/videos/${video.id}/jobs`, { body: { languages: chosen } });
      router.push(`/videos/${video.id}`);
    } catch (e) {
      setErr((e as Error).message);
      setPct(null);
    }
  }

  return (
    <Card className="relative p-6 sm:p-8">
      <form id="new" onSubmit={submit} className="space-y-6 scroll-mt-24">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            choose(e.dataTransfer.files[0]);
          }}
          className={`flex flex-col items-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors duration-200 ${
            drag ? "border-primary bg-violet-50" : file ? "border-secondary bg-background" : "border-border bg-background"
          }`}
        >
          <span className="grid h-12 w-12 place-items-center rounded-full bg-card text-primary shadow-sm ring-1 ring-border">
            <Upload />
          </span>
          {file ? (
            <>
              <p className="mt-3 max-w-full truncate font-medium">{file.name}</p>
              <p className="text-sm text-muted-foreground">{fmtBytes(file.size)}</p>
            </>
          ) : (
            <>
              <p className="mt-3 font-medium">Drop a video here</p>
              <p className="text-sm text-muted-foreground">MP4 or MOV, up to {fmtBytes(max)}{config?.max_duration_s ? ` and ${config.max_duration_s / 60} min` : ""}</p>
            </>
          )}
          <Button type="button" variant="secondary" size="sm" className="mt-4" onClick={() => inputRef.current?.click()}>
            {file ? "Choose another file" : "Browse files"}
          </Button>
          <input
            ref={inputRef}
            type="file"
            accept="video/mp4,video/quicktime,.mp4,.mov,.m4v"
            className="sr-only"
            tabIndex={-1}
            aria-label="Video file"
            onChange={(e) => choose(e.target.files?.[0])}
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm font-medium">Title</span>
            <input className={`${inputCls} mt-1.5`} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Team all-hands" />
          </label>
          <label className="block">
            <span className="text-sm font-medium">Spoken language</span>
            <select className={`${inputCls} mt-1.5 cursor-pointer`} value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="auto">Detect automatically</option>
              {langs.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
            </select>
          </label>
        </div>

        <fieldset>
          <legend className="text-sm font-medium">
            Dub into <span className="font-normal text-muted-foreground">({chosen.length} selected)</span>
          </legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {langs.filter((l) => l.code !== source).map((l) => {
              const on = targets.includes(l.code);
              return (
                <button
                  key={l.code}
                  type="button"
                  aria-pressed={on}
                  onClick={() => setTargets(on ? targets.filter((t) => t !== l.code) : [...targets, l.code])}
                  className={`h-9 cursor-pointer rounded-full px-3.5 text-sm transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                    on ? "bg-primary text-on-primary" : "bg-background text-foreground ring-1 ring-border hover:ring-secondary"
                  }`}
                >
                  {l.name}
                </button>
              );
            })}
          </div>
        </fieldset>

        {err && <ErrorNote>{err}</ErrorNote>}
        {pct !== null && (
          <div className="space-y-1.5" aria-live="polite">
            <div className="flex justify-between text-sm">
              <span className="text-muted-foreground">{pct < 100 ? "Uploading…" : "Starting dub…"}</span>
              <span className="tabular font-medium">{Math.round(pct)}%</span>
            </div>
            <Progress pct={pct} label="Upload progress" />
          </div>
        )}

        <Button type="submit" size="lg" className="w-full" disabled={!file || chosen.length === 0 || pct !== null}>
          {pct !== null ? <Spinner /> : null}
          {chosen.length > 1 ? `Dub into ${chosen.length} languages` : "Dub video"}
        </Button>
      </form>
    </Card>
  );
}
