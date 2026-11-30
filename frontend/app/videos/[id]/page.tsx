"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, Config, Job, VideoDetail } from "@/lib/api";
import { fmtClock, fmtDate, fmtDuration } from "@/lib/format";
import { ArrowLeft, Captions, Download, Pause, Play, Plus, Refresh, Trash, Volume, VolumeOff } from "@/components/icons";
import { Button, Card, ErrorNote, inputCls, LinkLike, Progress, StatusPill, Steps } from "@/components/ui";

export default function VideoPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [v, setV] = useState<VideoDetail | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [err, setErr] = useState("");
  const [addLang, setAddLang] = useState("");

  const load = useCallback(() => api<VideoDetail>(`/videos/${id}`).then(setV).catch((e) => setErr(e.message)), [id]);
  useEffect(() => {
    api<Config>("/config").then(setConfig).catch(() => {});
    load();
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [load]);

  async function act(fn: () => Promise<unknown>) {
    setErr("");
    try {
      await fn();
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  }

  if (!v)
    return err ? <ErrorNote>{err}</ErrorNote> : <div className="h-96 animate-pulse rounded-2xl bg-card/70 ring-1 ring-border/50" />;

  const done = v.jobs.filter((j) => j.status === "done" && j.video_url);
  const busy = v.jobs.some((j) => j.status === "queued" || j.status === "running");
  const existing = new Set(v.jobs.filter((j) => j.status !== "failed").map((j) => j.target_lang));
  const addable = config?.languages.filter((l) => l.code !== v.source_lang && !existing.has(l.code)) ?? [];

  return (
    <div className="space-y-8">
      <div>
        <Link href="/" className="inline-flex items-center gap-1.5 rounded text-sm text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
          <ArrowLeft className="h-4 w-4" /> All videos
        </Link>
        <div className="mt-3 flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <h1 className="truncate text-3xl font-semibold tracking-tight">{v.title}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {v.source_lang_name} · {fmtDuration(v.duration_s)} · added {fmtDate(v.created_at)}
            </p>
          </div>
          <Button
            variant="danger"
            size="sm"
            disabled={busy}
            title={busy ? "Wait for running dubs to finish" : undefined}
            onClick={() => confirm("Delete this video and all its dubs? This can't be undone.") && act(() => api(`/videos/${v.id}`, { method: "DELETE" })).then(() => router.push("/"))}
          >
            <Trash className="h-4 w-4" /> Delete video
          </Button>
        </div>
      </div>

      {err && <ErrorNote>{err}</ErrorNote>}
      {v.status === "failed" && v.error && <ErrorNote>{v.error}</ErrorNote>}

      {v.original_url && (done.length > 0 ? (
        <ComparePlayer originalUrl={v.original_url} sourceName={v.source_lang_name} dubs={done} />
      ) : (
        <Card className="overflow-hidden">
          <video src={`${v.original_url}#t=0.1`} controls preload="metadata" className="aspect-video w-full bg-black" />
          <p className="px-5 py-3 text-sm text-muted-foreground">Original · dubbed versions appear here as soon as they finish.</p>
        </Card>
      ))}

      <section aria-labelledby="langs" className="space-y-3">
        <h2 id="langs" className="text-lg font-semibold tracking-tight">Languages</h2>
        <div className="grid gap-3">
          {v.jobs.map((j) => <LanguageRow key={j.id} job={j} onAct={act} />)}
        </div>
        {addable.length > 0 && (
          <Card className="flex flex-wrap items-center gap-3 p-4">
            <label htmlFor="add-lang" className="text-sm font-medium">Add a language</label>
            <select id="add-lang" className={`${inputCls} w-52 cursor-pointer`} value={addLang} onChange={(e) => setAddLang(e.target.value)}>
              <option value="">Choose…</option>
              {addable.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
            </select>
            <Button size="md" disabled={!addLang} onClick={() => act(() => api(`/videos/${v.id}/jobs`, { body: { languages: [addLang] } })).then(() => setAddLang(""))}>
              <Plus className="h-4 w-4" /> Dub
            </Button>
          </Card>
        )}
      </section>
    </div>
  );
}

function LanguageRow({ job: j, onAct }: { job: Job; onAct: (fn: () => Promise<unknown>) => Promise<void> }) {
  const running = j.status === "queued" || j.status === "running";
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <h3 className="font-semibold">{j.lang_name}</h3>
          <StatusPill status={j.status} stage={j.stage} />
          {j.status === "done" && j.processing_s != null && (
            <span className="text-xs text-muted-foreground">made in {fmtDuration(j.processing_s)}</span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {j.status === "done" && (
            <>
              {j.download_video_url && <LinkLike href={j.download_video_url}><Download className="h-4 w-4" /> Video</LinkLike>}
              {j.download_audio_url && <LinkLike href={j.download_audio_url}><Download className="h-4 w-4" /> Audio</LinkLike>}
              {j.srt_url && <LinkLike href={j.srt_url}><Download className="h-4 w-4" /> Subtitles</LinkLike>}
            </>
          )}
          {j.status === "failed" && (
            <Button size="sm" variant="secondary" onClick={() => onAct(() => api(`/jobs/${j.id}/retry`, { method: "POST" }))}>
              <Refresh className="h-4 w-4" /> Retry
            </Button>
          )}
          {!running && (
            <Button size="sm" variant="ghost" aria-label={`Remove ${j.lang_name} dub`} onClick={() => confirm(`Remove the ${j.lang_name} dub?`) && onAct(() => api(`/jobs/${j.id}`, { method: "DELETE" }))}>
              <Trash className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
      {running && (
        <div className="mt-4 space-y-3">
          <Progress pct={j.progress_pct} label={`${j.lang_name} progress`} />
          <Steps stage={j.stage} />
        </div>
      )}
      {j.status === "failed" && <p className="mt-3 text-sm text-destructive">{j.error}</p>}
    </Card>
  );
}

/**
 * Original + one dub, side by side, driven by one transport. The original is the clock;
 * the dub is drift-corrected against it while playing. Only one track is audible at a time.
 */
function ComparePlayer({ originalUrl, sourceName, dubs }: { originalUrl: string; sourceName: string; dubs: Job[] }) {
  const [sel, setSel] = useState(dubs[0].target_lang);
  const dub = dubs.find((d) => d.target_lang === sel) ?? dubs[0];
  const orig = useRef<HTMLVideoElement>(null);
  const dubv = useRef<HTMLVideoElement>(null);
  const raf = useRef(0);
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const [hear, setHear] = useState<"dub" | "orig">("dub");
  const [cc, setCc] = useState(true);
  const [blocked, setBlocked] = useState("");

  const tick = useCallback(() => {
    const o = orig.current, d = dubv.current;
    if (o && d) {
      if (!o.paused && Math.abs(d.currentTime - o.currentTime) > 0.25) d.currentTime = o.currentTime;
      setT(o.currentTime);
    }
    raf.current = requestAnimationFrame(tick);
  }, []);

  useEffect(() => () => cancelAnimationFrame(raf.current), []);

  function pause() {
    orig.current?.pause();
    dubv.current?.pause();
    cancelAnimationFrame(raf.current);
    setPlaying(false);
  }

  async function play() {
    const o = orig.current, d = dubv.current;
    if (!o || !d) return;
    setBlocked("");
    if (o.ended || o.currentTime >= (o.duration || Infinity) - 0.05) o.currentTime = 0;
    d.currentTime = o.currentTime;
    try {
      await Promise.all([o.play(), d.play()]);
      setPlaying(true);
      cancelAnimationFrame(raf.current);
      raf.current = requestAnimationFrame(tick);
    } catch (e) {
      pause();
      setBlocked((e as Error).message || "The browser blocked playback.");
    }
  }

  function seek(to: number) {
    if (orig.current) orig.current.currentTime = to;
    if (dubv.current) dubv.current.currentTime = to;
    setT(to);
  }

  // switching language: stop, keep position, reload the dub at the same time
  function choose(lang: string) {
    if (lang === sel) return;
    pause();
    setSel(lang);
  }

  // captions on/off
  useEffect(() => {
    const tr = dubv.current?.textTracks?.[0];
    if (tr) tr.mode = cc ? "showing" : "hidden";
  }, [cc, sel]);

  const tile = (which: "orig" | "dub") => {
    const isOrig = which === "orig";
    const audible = hear === which;
    return (
      <figure className="relative overflow-hidden rounded-xl bg-black">
        <video
          key={isOrig ? "orig" : dub.target_lang}
          ref={isOrig ? orig : dubv}
          src={`${isOrig ? originalUrl : dub.video_url}#t=0.1`}
          preload="auto"
          playsInline
          muted={!audible}
          crossOrigin="anonymous"
          className="aspect-video w-full"
          onLoadedMetadata={(e) => {
            if (isOrig) setDur(e.currentTarget.duration);
            else {
              e.currentTarget.currentTime = orig.current?.currentTime ?? 0;
              const tr = e.currentTarget.textTracks?.[0];
              if (tr) tr.mode = cc ? "showing" : "hidden";
            }
          }}
          onEnded={() => isOrig && pause()}
        >
          {!isOrig && dub.vtt_url && <track kind="subtitles" src={dub.vtt_url} srcLang={dub.target_lang} label={dub.lang_name} default={cc} />}
        </video>
        <figcaption className="pointer-events-none absolute inset-x-0 top-0 flex h-14 items-start bg-gradient-to-b from-black/60 to-transparent px-3 py-2.5 text-sm font-medium text-white">
          <span>{isOrig ? `Original · ${sourceName}` : dub.lang_name}</span>
        </figcaption>
        <button
          type="button"
          onClick={() => setHear(which)}
          aria-pressed={audible}
          aria-label={audible ? `Hearing ${isOrig ? "original" : dub.lang_name}` : `Listen to ${isOrig ? "original" : dub.lang_name}`}
          className={`absolute right-2 top-2 inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-full px-3 text-xs font-medium backdrop-blur transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
            audible ? "bg-white text-foreground" : "bg-black/50 text-white hover:bg-black/70"
          }`}
        >
          {audible ? <Volume className="h-4 w-4" /> : <VolumeOff className="h-4 w-4" />}
          {audible ? "Playing audio" : "Listen"}
        </button>
      </figure>
    );
  };

  return (
    <Card className="p-4 sm:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold tracking-tight">Compare</h2>
        {dubs.length > 1 && (
          <div role="tablist" aria-label="Dubbed language" className="flex flex-wrap gap-1 rounded-full bg-muted p-1">
            {dubs.map((d) => (
              <button
                key={d.target_lang}
                role="tab"
                aria-selected={d.target_lang === sel}
                onClick={() => choose(d.target_lang)}
                className={`h-8 cursor-pointer rounded-full px-3 text-sm transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-ring ${
                  d.target_lang === sel ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {d.lang_name}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {tile("orig")}
        {tile("dub")}
      </div>

      <div className="mt-4 flex items-center gap-2 sm:gap-3">
        <button
          type="button"
          onClick={() => (playing ? pause() : play())}
          aria-label={playing ? "Pause both" : "Play both in sync"}
          className="grid h-12 w-12 shrink-0 cursor-pointer place-items-center rounded-full bg-primary text-on-primary shadow-md shadow-primary/30 transition-colors duration-200 hover:bg-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          {playing ? <Pause /> : <Play className="h-5 w-5 translate-x-px" />}
        </button>
        <span className="tabular shrink-0 text-xs text-muted-foreground sm:w-24 sm:text-sm">
          {fmtClock(t)} / {fmtClock(dur)}
        </span>
        <input
          type="range"
          min={0}
          max={dur || 0}
          step={0.1}
          value={Math.min(t, dur || 0)}
          onChange={(e) => seek(Number(e.target.value))}
          aria-label="Seek"
          className="h-2 min-w-0 flex-1 cursor-pointer accent-primary"
        />
        <button
          type="button"
          onClick={() => setCc(!cc)}
          aria-pressed={cc}
          aria-label="Subtitles on the dub"
          title="Subtitles"
          className={`grid h-11 w-11 shrink-0 cursor-pointer place-items-center rounded-lg transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-ring ${
            cc ? "bg-violet-50 text-primary" : "text-muted-foreground hover:bg-muted"
          }`}
        >
          <Captions />
        </button>
      </div>
      {blocked && <p className="mt-2 text-sm text-destructive">Playback didn&apos;t start: {blocked}</p>}
    </Card>
  );
}
