"use client";
import { ReactNode, useState } from "react";
import { Alert, CLS_COLOR, SEV, Severity, hhmm } from "@/lib/api";

export function Panel({ title, right, children, className = "", bodyClass = "" }: {
  title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; bodyClass?: string;
}) {
  return (
    <section className={`flex min-h-0 flex-col rounded-xl border border-ink-700 bg-ink-900 ${className}`}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-ink-700 px-4 py-2.5">
          <h2 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">{title}</h2>
          {right}
        </header>
      )}
      <div className={`min-h-0 flex-1 ${bodyClass}`}>{children}</div>
    </section>
  );
}

export function SeverityBadge({ severity, muted = false }: { severity: Severity; muted?: boolean }) {
  const s = SEV[severity];
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset
      ${muted ? "bg-ink-800 text-slate-400 ring-ink-600" : `${s.bg} ${s.text} ${s.ring}`}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${muted ? "bg-slate-500" : s.dot}`} />
      {s.label}
    </span>
  );
}

export function ClassDot({ cls }: { cls: string }) {
  return <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: CLS_COLOR[cls] ?? "#94a3b8" }} />;
}

export function Chip({ children, onClick, active = false, title }: {
  children: ReactNode; onClick?: () => void; active?: boolean; title?: string;
}) {
  const cls = `inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-colors
    ${active ? "border-brand/60 bg-brand/10 text-teal-200" : "border-ink-600 bg-ink-800 text-slate-300"}
    ${onClick ? "hover:border-brand/50 hover:text-white cursor-pointer" : ""}`;
  return onClick
    ? <button type="button" className={cls} onClick={onClick} title={title}>{children}</button>
    : <span className={cls} title={title}>{children}</span>;
}

export function AlertCard({ a, onFrame, compact = false }: { a: Alert; onFrame?: (id: number) => void; compact?: boolean }) {
  const [open, setOpen] = useState(!compact);
  const suppressed = a.status === "suppressed";
  return (
    <article className={`slide-in rounded-lg border p-3 ${suppressed ? "border-ink-700 bg-ink-850/60" :
      a.severity === "critical" ? "border-rose-500/40 bg-rose-500/[0.06]" : "border-ink-600 bg-ink-850"}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={a.severity} muted={suppressed} />
            <span className="font-mono text-xs text-slate-400">{hhmm(a.ts)}</span>
            <span className="text-[11px] uppercase tracking-wide text-slate-500">{a.category}</span>
            {suppressed && <span className="text-[11px] text-slate-500">· suppressed</span>}
          </div>
          <p className={`mt-1.5 text-sm font-medium leading-snug ${suppressed ? "text-slate-400" : "text-slate-100"}`}>
            {a.headline || a.message}
          </p>
        </div>
        {onFrame && (
          <button onClick={() => onFrame(a.frame_id)}
            className="shrink-0 rounded border border-ink-600 px-1.5 py-0.5 font-mono text-[11px] text-slate-400 hover:border-brand/50 hover:text-teal-200">
            F{a.frame_id}
          </button>
        )}
      </div>
      {suppressed && <p className="mt-1 text-xs text-slate-500">{a.suppress_reason}</p>}
      {!suppressed && (
        <>
          {a.reasoning && <p className="mt-2 text-[13px] leading-relaxed text-slate-300">{a.reasoning}</p>}
          {compact && (
            <button onClick={() => setOpen(!open)} className="mt-2 text-xs text-teal-300/80 hover:text-teal-200">
              {open ? "Hide evidence" : "Evidence & actions"}
            </button>
          )}
          {open && (
            <div className="mt-2 grid gap-3">
              {a.recommendations.length > 0 && (
                <div>
                  <h4 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Recommended</h4>
                  <ol className="mt-1 space-y-1">
                    {a.recommendations.map((r, i) => (
                      <li key={i} className="flex gap-2 text-[13px] text-slate-200">
                        <span className="font-mono text-teal-300/70">{i + 1}</span>{r}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
              {a.evidence.length > 0 && (
                <div>
                  <h4 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Evidence from memory</h4>
                  <ul className="mt-1 space-y-0.5">
                    {a.evidence.map((e, i) => <li key={i} className="text-xs leading-relaxed text-slate-400">· {e}</li>)}
                  </ul>
                </div>
              )}
              <p className="text-[10px] text-slate-600">
                Rule <span className="font-mono">{a.rule_id}</span> · reasoning by {a.triage_source === "llm" ? "AI model" : "template"}
              </p>
            </div>
          )}
        </>
      )}
    </article>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-24 items-center justify-center p-6 text-center text-sm text-slate-500">{children}</div>;
}

export function Spinner() {
  return <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-600 border-t-brand" />;
}
