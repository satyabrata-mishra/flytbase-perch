"use client";
import { useState } from "react";
import { Incident, Mission, ResponsePlan, SEV, api, hhmm } from "@/lib/api";
import { useDecisions } from "@/lib/decisions";
import { useFetch } from "@/lib/useFetch";
import { ResponseCard, planAt, useFlightSim } from "./ResponseCard";
import { SiteMap } from "./SiteMap";
import { Rich } from "./AskView";
import { ClassDot, Empty, Panel, SeverityBadge, Spinner } from "./ui";

const CLS_BY_PREFIX: Record<string, string> = { V: "vehicle", P: "person", A: "animal", H: "hazard" };
const RANK = { critical: 4, high: 3, medium: 2, low: 1, info: 0 };

export function IncidentsView({ mission, onFrame }: { mission: Mission; onFrame: (id: number) => void }) {
  const incidents = useFetch<Incident[]>("incidents", api.incidents).data ?? null;
  const [picked, setPicked] = useState<string | null>(null);
  const plans = useFetch<ResponsePlan[]>("responses", api.responses).data ?? [];
  if (!incidents) return <Empty><Spinner /></Empty>;
  if (!incidents.length) return <Empty>No incidents: nothing raised an alert on this mission.</Empty>;

  // Default to the most serious incident; among equals, the one with the most alerts.
  const worst = [...incidents].sort((a, b) =>
    RANK[b.severity] - RANK[a.severity] || b.alert_ids.length - a.alert_ids.length || a.start.localeCompare(b.start))[0];
  const sel = incidents.find((i) => i.id === picked) ?? worst;
  const t0 = new Date(mission.start).getTime(), t1 = new Date(mission.end).getTime();
  const pct = (ts: string) => Math.max(0, Math.min(100, ((new Date(ts).getTime() - t0) / (t1 - t0)) * 100));

  return (
    <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-12">
      <Panel className="lg:col-span-4 lg:h-[78vh]" title={`Incidents · ${incidents.length}`}
        right={<span className="text-[11px] text-slate-500">{mission.stats.alerts_raised} alerts grouped</span>}
        bodyClass="overflow-y-auto p-3 space-y-3">
        {/* 24 h strip: where each incident sits in the mission */}
        <div>
          <div className="relative h-7 rounded-md bg-ink-850 ring-1 ring-inset ring-ink-700">
            {incidents.map((i) => (
              <button key={i.id} onClick={() => setPicked(i.id)} title={`${i.id} · ${i.report.title}`}
                aria-label={`Select ${i.id}`}
                className={`absolute top-1 h-5 min-w-2 rounded ${SEV[i.severity].dot} ${sel.id === i.id ? "ring-2 ring-white/80" : "opacity-70 hover:opacity-100"}`}
                style={{ left: `${pct(i.start)}%`, width: `${Math.max(pct(i.end) - pct(i.start), 0.8)}%` }} />
            ))}
          </div>
          <div className="mt-1 flex justify-between font-mono text-[10px] text-slate-500">
            <span>06:00</span><span>12:00</span><span>18:00</span><span>00:00</span><span>06:00</span>
          </div>
        </div>

        {incidents.map((i) => (
          <button key={i.id} onClick={() => setPicked(i.id)}
            className={`w-full rounded-lg border p-3 text-left transition-colors ${sel.id === i.id ? "border-brand/50 bg-brand/[0.06]" : "border-ink-700 bg-ink-850 hover:border-ink-600"}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[11px] text-slate-500">{i.id} · {hhmm(i.start)}–{hhmm(i.end)}</span>
              <SeverityBadge severity={i.severity} />
            </div>
            <p className="mt-1.5 text-sm font-medium text-slate-100">{i.report.title}</p>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-400">
              <span>{i.alert_ids.length} alert{i.alert_ids.length === 1 ? "" : "s"}</span>
              {i.entities.map((e) => (
                <span key={e.id} className="inline-flex items-center gap-1"><ClassDot cls={CLS_BY_PREFIX[e.id[0]] ?? ""} />{e.id}</span>
              ))}
              {i.related.some((r) => r.kind === "same_entity") && <span className="text-teal-300/80">↺ seen before</span>}
            </div>
          </button>
        ))}
      </Panel>

      <Panel key={sel.id} className="lg:col-span-8 lg:h-[78vh]" title="Case file" bodyClass="overflow-y-auto p-4"
        right={<span className="text-[11px] text-slate-500">
          {sel.report_source === "llm" ? `Report by ${mission.llm_name ?? "AI model"}` : "Report from template"}</span>}>
        <CaseFile inc={sel} onFrame={onFrame} onIncident={setPicked} mission={mission}
          plan={plans.find((p) => p.incident_id === sel.id)} />
      </Panel>
    </div>
  );
}

function CaseFile({ inc, onFrame, onIncident, mission, plan }: {
  inc: Incident; onFrame: (id: number) => void; onIncident: (id: string) => void; mission: Mission; plan?: ResponsePlan;
}) {
  const r = inc.report;
  return (
    <article className="space-y-5">
      <header>
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs text-slate-500">{inc.id}</span>
          <SeverityBadge severity={inc.severity} />
          <span className="text-xs text-slate-400">{inc.kind} · {inc.start.slice(5, 10)} {hhmm(inc.start)}–{hhmm(inc.end)}</span>
        </div>
        <h2 className="mt-1.5 text-lg font-semibold text-slate-50">{r.title}</h2>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {inc.entities.map((e) => (
            <span key={e.id} className="inline-flex items-center gap-1.5 rounded-md border border-ink-600 bg-ink-800 px-2 py-1 text-xs text-slate-200">
              <ClassDot cls={CLS_BY_PREFIX[e.id[0]] ?? ""} /><span className="font-mono text-slate-400">{e.id}</span>{e.label}
              {e.allowlist && <span className="text-emerald-300">· allowlisted</span>}
            </span>
          ))}
          {inc.zones.map((z) => (
            <span key={z.id} className="rounded-md border border-ink-700 px-2 py-1 text-xs text-slate-400">{z.name}</span>
          ))}
        </div>
      </header>

      <section className="text-sm leading-relaxed text-slate-200"><Rich text={r.summary} onFrame={onFrame} /></section>

      <section className={`rounded-lg px-3.5 py-2.5 text-sm ring-1 ring-inset ${SEV[inc.severity].bg} ${SEV[inc.severity].ring}`}>
        <span className={`mr-2 text-[10px] font-semibold uppercase tracking-wider ${SEV[inc.severity].text}`}>Assessment</span>
        <span className="text-slate-100">{r.assessment}</span>
      </section>

      {plan && <ResponseFlight plan={plan} mission={mission} />}

      <div className="grid gap-4 md:grid-cols-2">
        <section>
          <H>Recommended actions</H>
          <ol className="space-y-1.5 text-sm text-slate-200">
            {r.recommended_actions.map((a, i) => (
              <li key={i} className="flex gap-2"><span className="font-mono text-teal-300">{i + 1}</span><span>{a}</span></li>
            ))}
          </ol>
        </section>
        {r.open_questions.length > 0 && (
          <section>
            <H>Open questions for the guard</H>
            <ul className="space-y-1.5 text-sm text-slate-300">
              {r.open_questions.map((q, i) => <li key={i} className="flex gap-2"><span className="text-slate-500">?</span><span>{q}</span></li>)}
            </ul>
          </section>
        )}
      </div>

      {(inc.history.length > 0 || inc.related.length > 0) && (
        <section>
          <H>Memory &amp; connections</H>
          <ul className="space-y-1.5 text-sm">
            {inc.history.map((h, i) => (
              <li key={`h${i}`} className="flex items-start gap-2 text-slate-300">
                <span className="mt-0.5 text-teal-300">↺</span>
                <span>{h.text}{h.frame_id && <FrameBtn id={h.frame_id} onFrame={onFrame} />}</span>
              </li>
            ))}
            {inc.related.map((rel, i) => (
              <li key={`r${i}`} className="flex items-start gap-2">
                <span className={`mt-0.5 ${rel.kind === "same_entity" ? "text-teal-300" : "text-amber-300"}`}>
                  {rel.kind === "same_entity" ? "↔" : "≈"}</span>
                <span className={rel.kind === "same_entity" ? "text-slate-300" : "text-slate-400"}>
                  <Rich text={rel.text.replace(/:? ?see INC-\d+ \(([^)]+)\)\.?$/, " ($1).")} onFrame={onFrame} />
                  <button onClick={() => onIncident(rel.incident_id)}
                    className="mt-0.5 font-mono text-[11px] text-teal-300 underline decoration-teal-300/40 underline-offset-2 hover:text-teal-200">
                    open {rel.incident_id} →</button>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <H>Timeline · {inc.frames.length} frames</H>
        <ol className="relative ml-1.5 space-y-0 border-l border-ink-700">
          {inc.timeline.map((t, i) => (
            <li key={i} className="relative py-1.5 pl-4">
              <span className={`absolute -left-[5px] top-3 h-2.5 w-2.5 rounded-full ring-2 ring-ink-900 ${t.kind === "alert" ? SEV[t.severity ?? "info"].dot : "bg-ink-600"}`} />
              <div className={`flex flex-wrap items-baseline gap-x-2 text-sm ${t.kind === "alert" ? "text-slate-50" : "text-slate-300"}`}>
                <span className="font-mono text-xs text-slate-500">{hhmm(t.ts)}</span>
                <FrameBtn id={t.frame_id} onFrame={onFrame} />
                {t.kind === "alert"
                  ? <><SeverityBadge severity={t.severity ?? "info"} /><span className="font-medium">{t.text}</span></>
                  : <span>{t.text.replace(/, \d{2}:\d{2}\.$/, "")}</span>}
              </div>
            </li>
          ))}
        </ol>
      </section>

      {inc.evidence.length > 0 && (
        <details className="rounded-lg border border-ink-700 bg-ink-850 px-3.5 py-2.5 text-sm">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wider text-slate-400">
            Evidence from memory ({inc.evidence.length})</summary>
          <ul className="mt-2 space-y-1 text-slate-300">{inc.evidence.map((e, i) => <li key={i}>· {e}</li>)}</ul>
        </details>
      )}
    </article>
  );
}

function ResponseFlight({ plan, mission }: { plan: ResponsePlan; mission: Mission }) {
  const d = useDecisions()[plan.id];
  const { path, home } = planAt(plan, null);
  const ghost = useFlightSim(path, d === "approved");
  return (
    <div className="grid gap-3 md:grid-cols-5">
      <div className="self-start rounded-lg border border-ink-700 bg-ink-850 p-2 md:col-span-2">
        <div className="aspect-[212/152]">
          <SiteMap zones={mission.site.zones} size={mission.site.size} ghost={ghost}
            highlight={plan.trigger.zone} drone={{ x: plan.start.x, y: plan.start.y, heading: 0 }}
            route={d === "rejected" ? null : { path, home, approved: d === "approved" }} />
        </div>
        <p className="mt-1 px-1 text-[10.5px] text-slate-500">
          <span className="text-teal-300">▲</span> drone when the plan was made · <span className="text-amber-300">◆</span> targets ·
          dotted: return to dock</p>
      </div>
      <div className="md:col-span-3"><ResponseCard plan={plan} /></div>
    </div>
  );
}

function H({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{children}</h3>;
}

function FrameBtn({ id, onFrame }: { id: number; onFrame: (id: number) => void }) {
  return (
    <button onClick={() => onFrame(id)}
      className="mx-0.5 rounded border border-brand/40 bg-brand/10 px-1 font-mono text-[11px] text-teal-200 hover:bg-brand/20">F{id}</button>
  );
}
