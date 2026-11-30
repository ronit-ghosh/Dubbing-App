import { STEPS, stepIndex } from "@/lib/format";
import { Alert as AlertIcon, Check, Spinner } from "./icons";

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
};

const focus = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

export function Button({ variant = "primary", size = "md", className = "", ...p }: BtnProps) {
  const sizes = { sm: "h-9 px-3 text-sm", md: "h-11 px-4 text-sm", lg: "h-12 px-6 text-base" };
  const variants = {
    primary: "bg-primary text-on-primary hover:bg-primary-hover shadow-sm shadow-primary/25",
    secondary: "bg-card text-foreground ring-1 ring-border hover:bg-muted",
    ghost: "text-muted-foreground hover:bg-muted hover:text-foreground",
    danger: "text-destructive hover:bg-red-50",
  };
  return (
    <button
      className={`inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-lg font-medium transition-colors duration-200 disabled:cursor-not-allowed disabled:opacity-50 ${focus} ${sizes[size]} ${variants[variant]} ${className}`}
      {...p}
    />
  );
}

export function LinkLike({ href, children, className = "", download }: { href: string; children: React.ReactNode; className?: string; download?: boolean }) {
  return (
    <a
      href={href}
      download={download}
      className={`inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg px-3 text-sm font-medium text-foreground ring-1 ring-border transition-colors duration-200 hover:bg-muted ${focus} ${className}`}
    >
      {children}
    </a>
  );
}

export function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <div className={`rounded-2xl bg-card shadow-sm ring-1 ring-border/70 ${className}`}>{children}</div>;
}

export function ErrorNote({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">
      <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

export function Progress({ pct, label }: { pct: number; label: string }) {
  return (
    <div
      className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
    >
      <div
        className="h-full rounded-full bg-gradient-to-r from-primary to-accent transition-[width] duration-500 ease-out"
        style={{ width: `${Math.max(3, Math.min(100, pct))}%` }}
      />
    </div>
  );
}

/** Small status pill: done / failed / working. Never color alone — always an icon + word. */
export function StatusPill({ status, stage }: { status: string; stage: string }) {
  if (status === "done")
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-success">
        <Check className="h-3.5 w-3.5" /> Ready
      </span>
    );
  if (status === "failed")
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-destructive">
        <AlertIcon className="h-3.5 w-3.5" /> Failed
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-primary">
      <Spinner className="h-3 w-3" /> {STEPS[stepIndex(stage)].label}
    </span>
  );
}

/** "Step 2 of 4" indicator for a running dub. */
export function Steps({ stage }: { stage: string }) {
  const at = stepIndex(stage);
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs" aria-label={`Step ${at + 1} of ${STEPS.length}`}>
      {STEPS.map((s, i) => (
        <li key={s.key} className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 ${i < at ? "text-success" : i === at ? "font-medium text-primary" : "text-muted-foreground/70"}`}
            aria-current={i === at ? "step" : undefined}
          >
            {i < at ? <Check className="h-3.5 w-3.5" /> : <span className={`h-1.5 w-1.5 rounded-full ${i === at ? "bg-primary" : "bg-border"}`} />}
            {s.label}
          </span>
          {i < STEPS.length - 1 && <span className="h-px w-4 bg-border" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

export const inputCls =
  "h-11 w-full rounded-lg bg-card px-3 text-sm text-foreground ring-1 ring-border placeholder:text-muted-foreground/70 outline-none transition-shadow duration-200 focus:ring-2 focus:ring-ring";
