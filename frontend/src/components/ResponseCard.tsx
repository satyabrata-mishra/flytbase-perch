"use client";
import { useEffect, useState } from "react";
import { ResponsePlan, Waypoint, hhmm } from "@/lib/api";
import { decide, useDecisions } from "@/lib/decisions";

type Pt = { x: number; y: number; kind?: string };
const SIM_SPEED = 40; // site metres per second on screen: 4x the planned 10 m/s cruise

/** The part of a plan the agent had decided by `now` (ISO time); the whole plan when now is null. */
export function planAt(plan: ResponsePlan, now: string | null) {
  const path: Waypoint[] = plan.waypoints.filter((w) => w.kind !== "return" && (now == null || w.ts <= now));
  const last = path[path.length - 1] ?? plan.start;
  return { path, home: [last, plan.dock], updates: plan.updates.filter((u) => now == null || u.ts <= now) };
}

function pointAt(path: Pt[], d: number) {
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i], seg = Math.hypot(b.x - a.x, b.y - a.y);
    if (d <= seg || i === path.length - 1) {
      const t = seg ? Math.min(1, d / seg) : 1;
      // SVG y is flipped, so north (+y) is heading 0 and the angle runs clockwise.
      return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, heading: (Math.atan2(b.x - a.x, b.y - a.y) * 180) / Math.PI };
    }
    d -= seg;
  }
  return { ...path[0], heading: 0 };
}

const lengthOf = (path: Pt[]) => path.slice(1).reduce((s, b, i) => s + Math.hypot(b.x - path[i].x, b.y - path[i].y), 0);

/** Simulated flight along the (growing) planned path; loops the last orbit once on station. */
export function useFlightSim(path: Pt[], active: boolean) {
  const [clock, setClock] = useState<{ start: number | null; now: number }>({ start: null, now: 0 });
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setClock((c) => { const n = performance.now(); return { start: c.start ?? n, now: n }; }), 50);
    return () => { clearInterval(t); setClock({ start: null, now: 0 }); };
  }, [active]);
  if (!active || path.length < 2) return null;
  const total = lengthOf(path);
  let d = clock.start == null ? 0 : ((clock.now - clock.start) / 1000) * SIM_SPEED;
  if (d > total) {
    // On station: keep circling the final orbit, if the plan ends in one; otherwise hold at the last point.
    let k = path.length - 1;
    while (k > 0 && path[k].kind === "orbit") k--;
    const orbitStart = lengthOf(path.slice(0, k + 2));
    d = k >= path.length - 2 ? total : orbitStart + ((d - orbitStart) % Math.max(1, total - orbitStart));
  }
  return pointAt(path, d);
}

export function ResponseCard({ plan, now = null, compact = false }: { plan: ResponsePlan; now?: string | null; compact?: boolean }) {
  const decision = useDecisions()[plan.id];
  const { updates } = planAt(plan, now);
  const cov = plan.coverage;
  const showCov = cov && (now == null || now >= cov.to);
  return (
    <section className="rounded-lg border border-amber-400/30 bg-amber-400/[0.04] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-300">Response flight</span>
        <span className="font-mono text-[11px] text-slate-500">{plan.id.replace(/-\d{6,}$/, "")} · proposed {hhmm(plan.trigger.ts)}</span>
        <span className="ml-auto rounded bg-ink-800 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-slate-400"
          title="No drone is connected: approved plans run as a simulation on the map.">Simulated</span>
      </div>
      <p className="mt-1 text-sm font-medium text-slate-100">{plan.title}</p>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        {!decision && <>
          <button onClick={() => decide(plan.id, "approved")}
            className="rounded-md bg-amber-400 px-3 py-1.5 text-xs font-semibold text-ink-950 hover:bg-amber-300">Approve flight</button>
          <button onClick={() => decide(plan.id, "rejected")}
            className="rounded-md border border-ink-600 px-3 py-1.5 text-xs text-slate-300 hover:border-slate-400">Reject</button>
          <span className="text-[11px] text-amber-200/80">Awaiting operator approval</span>
        </>}
        {decision && <>
          <span className={`text-xs ${decision === "approved" ? "text-amber-200" : "text-slate-400"}`}>
            {decision === "approved" ? "✓ Approved: simulated drone flying the plan (map, 4× speed)" : "✕ Rejected: the drone stays on its patrol route"}</span>
          <button onClick={() => decide(plan.id, null)} className="text-[11px] text-slate-500 underline underline-offset-2 hover:text-slate-300">undo</button>
        </>}
      </div>

      <dl className={`mt-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 font-mono text-[11px] ${compact ? "" : "sm:grid-cols-4"}`}>
        <div><dt className="text-slate-500">route</dt><dd className="text-slate-200">{plan.distance_m} m</dd></div>
        <div><dt className="text-slate-500">to target</dt><dd className="text-slate-200">{plan.transit_s < 2 ? "overhead now" : `${plan.transit_s} s`}</dd></div>
        <div><dt className="text-slate-500">hold up to</dt><dd className="text-slate-200">{plan.hold_max_min} min</dd></div>
        <div><dt className="text-slate-500">battery</dt><dd className="text-slate-200">{plan.battery.now}% · land ≥{plan.battery.reserve}%</dd></div>
      </dl>

      <ol className="mt-2.5 space-y-1 text-[13px] text-slate-200">
        {plan.steps.map((s, i) => (
          <li key={i} className="flex gap-2">
            <span className="font-mono text-amber-300/80">{i + 1}</span>
            <span className={s.needs_approval ? "text-amber-100" : ""}>{s.text}</span>
          </li>
        ))}
      </ol>
      {updates.length > 0 && (
        <ul className="mt-2 space-y-1 border-l border-amber-400/30 pl-3 text-[13px] text-slate-300">
          {updates.map((u, i) => <li key={i}><span className="text-amber-300">↻</span> {u.text}</li>)}
        </ul>
      )}

      {showCov && cov && (
        <div className="mt-3 rounded-md bg-ink-900/70 p-2.5 text-[12.5px] text-slate-300">
          <div className="mb-1.5 flex h-2 overflow-hidden rounded-full bg-ink-700" aria-hidden>
            <div className="bg-teal-400" style={{ width: `${(cov.patrol_frames_with_target / cov.frames) * 100}%` }} />
          </div>
          What actually happened: on its scripted patrol the drone had the target in view in only{" "}
          <b className="text-slate-100">{cov.patrol_frames_with_target} of {cov.frames} minutes</b> ({hhmm(cov.from)}–{hhmm(cov.to)}).
          The rest of the time it was over {cov.elsewhere_zones.join(", ")}. This plan keeps the target in view instead.
        </div>
      )}

      <details className="mt-2.5 text-[12px]" open={!compact}>
        <summary className="cursor-pointer text-slate-500 hover:text-slate-300">Why fly, and the limits it keeps</summary>
        <ul className="mt-1.5 space-y-0.5 text-slate-300">{plan.why.map((w, i) => <li key={i}>· {w}</li>)}</ul>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {plan.limits.map((l) => <span key={l} className="rounded border border-ink-600 px-1.5 py-0.5 text-[11px] text-slate-400">{l}</span>)}
        </div>
        <p className="mt-1.5 text-slate-500">Planned by deterministic code with hard limits; the AI model never sends flight commands.</p>
      </details>
    </section>
  );
}
