export function fmtClock(seconds: number) {
  if (!Number.isFinite(seconds)) return "0:00";
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function fmtDuration(seconds: number | null | undefined) {
  if (!seconds) return "—";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
}

export function fmtBytes(n: number) {
  if (n > 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GB`;
  if (n > 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.round(n / 1024)} KB`;
}

export function fmtDate(s: string) {
  return new Date(s).toLocaleDateString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** The pipeline as the user sees it: 4 steps instead of internal stage names. */
export const STEPS = [
  { key: "listen", label: "Listening", stages: ["queued", "ingest", "separate", "transcribe", "diarize"] },
  { key: "translate", label: "Translating", stages: ["translate"] },
  { key: "voice", label: "Voicing", stages: ["voice"] },
  { key: "mix", label: "Mixing", stages: ["mix"] },
];

export function stepIndex(stage: string) {
  const i = STEPS.findIndex((s) => s.stages.includes(stage));
  return i < 0 ? 0 : i;
}
