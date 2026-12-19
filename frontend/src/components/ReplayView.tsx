"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, FrameResult, Mission, ResponsePlan, SEV, api, hhmm } from "@/lib/api";
import { useDecisions } from "@/lib/decisions";
import { useFetch } from "@/lib/useFetch";
import { AlertCard, ClassDot, Empty, Panel } from "./ui";
import { MapMarker, SiteMap } from "./SiteMap";
import { ResponseCard, planAt, useFlightSim } from "./ResponseCard";

const SPEEDS = [1, 4, 12, 30];

export function ReplayView({ mission, results, onFrame }: {
  mission: Mission; results: FrameResult[]; onFrame: (id: number) => void;
}) {
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(4);
  const [showSuppressed, setShowSuppressed] = useState(false);
  const last = results.length - 1;
  const plans = useFetch<ResponsePlan[]>("responses", api.responses).data;
  const decisions = useDecisions();
  // The replay stops where the agent proposes a response flight, so the operator can decide.
  const stopAt = useMemo(() => new Set((plans ?? []).filter((p) => !decisions[p.id])
    .map((p) => results.findIndex((r) => r.frame.id === p.trigger.frame_id))), [plans, decisions, results]);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setIdx((i) => {
      if (i >= last || stopAt.has(i + 1)) { setPlaying(false); return Math.min(i + 1, last); }
      return i + 1;
    }), 900 / speed);
    return () => clearInterval(t);
  }, [playing, speed, last, stopAt]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input,textarea,select")) return;
      if (e.code === "Space") { e.preventDefault(); setPlaying((p) => !p); }
      if (e.code === "ArrowRight") setIdx((i) => Math.min(last, i + 1));
      if (e.code === "ArrowLeft") setIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [last]);

  const cur = results[idx];
  const seen = useMemo(() => results.slice(0, idx + 1), [results, idx]);
  const alerts = useMemo(() => seen.flatMap((r) => r.alerts).filter((a) => showSuppressed || a.status === "raised").reverse(),
    [seen, showSuppressed]);
  const log = useMemo(() => seen.flatMap((r) => r.detections.map((d) => ({ ...d, alert: r.alerts.some((a) => a.status === "raised") })))
    .reverse().slice(0, 80), [seen]);
  const trail = useMemo(() => seen.slice(-10).filter((r) => r.frame.x != null).map((r) => ({ x: r.frame.x!, y: r.frame.y! })), [seen]);
  const raisedIdx = useMemo(() => results.map((r, i) => (r.alerts.some((a) => a.status === "raised") ? i : -1)).filter((i) => i >= 0), [results]);

  const f = cur.frame;
  const markers: MapMarker[] = cur.detections.map((d) => ({
    id: d.entity_id, cls: d.cls, x: f.x ?? 0, y: f.y ?? 0, label: d.summary,
    alert: cur.alerts.some((a) => a.status === "raised" && (a.entity_id === d.entity_id || d.cls === "hazard")),
  }));
  // The response flight for the incident in progress: proposed at its trigger frame, shown until shortly after it ends.
  const plan = (plans ?? []).filter((p) => p.trigger.frame_id <= f.id
    && new Date(f.ts).getTime() <= new Date(p.coverage?.to ?? p.trigger.ts).getTime() + 3 * 60e3).at(-1);
  const sofar = plan ? planAt(plan, f.ts) : null;
  const approved = !!plan && decisions[plan.id] === "approved";
  const ghost = useFlightSim(sofar?.path ?? [], approved);
  const curRaised = cur.alerts.filter((a) => a.status === "raised");
  const topSev = curRaised.sort((a, b) => sevRank(b) - sevRank(a))[0];

  const jump = (dir: 1 | -1) => {
    const next = dir === 1 ? raisedIdx.find((i) => i > idx) : [...raisedIdx].reverse().find((i) => i < idx);
    if (next != null) { setIdx(next); setPlaying(false); }
  };

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
      {/* camera feed */}
      <Panel className="lg:col-span-5" title={<span className="flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${playing ? "animate-pulse bg-rose-500" : "bg-slate-600"}`} />Drone feed</span>}
        right={<span className="font-mono text-xs text-slate-500">Frame {f.id} / {results[last].frame.id}</span>}
        bodyClass="flex flex-col">
        <div className={`scanlines relative m-3 flex aspect-video items-center justify-center overflow-hidden rounded-lg border bg-gradient-to-b from-ink-800 to-ink-950
          ${topSev ? (topSev.severity === "critical" ? "border-rose-500/60" : "border-orange-500/50") : "border-ink-700"}`}>
          {f.image
            // eslint-disable-next-line @next/next/no-img-element
            ? <img src={f.image} alt={f.description} className="absolute inset-0 h-full w-full object-cover opacity-80" />
            : null}
          <div className="absolute left-3 top-2.5 flex items-center gap-2 font-mono text-[11px] text-slate-400">
            <span className="rounded bg-black/50 px-1.5 py-0.5 text-teal-300">CAM</span>{f.zone_name}
          </div>
          <div className="absolute right-3 top-2.5 rounded bg-black/50 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
            {f.ts.slice(0, 10)} {f.ts.slice(11, 19)}
          </div>
          <p className="relative max-w-[85%] text-center text-lg font-medium leading-snug text-slate-100 drop-shadow md:text-xl">
            “{f.description}”
          </p>
          <div className="absolute bottom-2.5 left-3 right-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-slate-400">
            <span>ALT {f.alt_m?.toFixed(0)} m</span>
            <span>HDG {f.heading_deg?.toFixed(0)}°</span>
            <span className={f.battery_pct != null && f.battery_pct < 25 ? "text-rose-400" : ""}>BAT {f.battery_pct?.toFixed(0)}%</span>
            <span className="uppercase">{f.mode?.replaceAll("_", " ")}</span>
            <span className="ml-auto">{f.lat?.toFixed(5)}, {f.lon?.toFixed(5)}</span>
          </div>
          {topSev && (
            <div className={`absolute inset-x-0 top-10 mx-auto w-fit rounded-md px-2 py-1 text-xs font-semibold ${SEV[topSev.severity].bg} ${SEV[topSev.severity].text}`}>
              ⚠ {topSev.rule_name}
            </div>
          )}
        </div>
        <div className="px-3 pb-3">
          <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Detections in this frame</h3>
          <div className="mt-1.5 flex min-h-8 flex-wrap gap-1.5">
            {cur.detections.length === 0 && <span className="text-xs text-slate-600">Nothing of interest. Patrol frame indexed.</span>}
            {cur.detections.map((d, i) => (
              <span key={i} className="inline-flex items-center gap-1.5 rounded-md border border-ink-600 bg-ink-800 px-2 py-1 text-xs text-slate-200">
                <ClassDot cls={d.cls} /><span className="font-mono text-slate-400">{d.entity_id}</span>
                {d.label?.split(" · ")[1]}<span className="text-slate-500">· {d.action}</span>
              </span>
            ))}
          </div>
          {plan && <div className="mt-3"><ResponseCard key={plan.id} plan={plan} now={f.ts} compact /></div>}
        </div>
      </Panel>

      {/* site map */}
      <Panel className="lg:col-span-4" title="Site map · telemetry" bodyClass="p-3"
        right={<span className="text-xs text-slate-500">{mission.site.name}</span>}>
        <div className="relative h-full min-h-72">
          <SiteMap zones={mission.site.zones} size={mission.site.size} trail={trail} markers={markers} highlight={f.zone}
            drone={f.x != null ? { x: f.x, y: f.y!, heading: f.heading_deg ?? 0 } : null}
            route={sofar && plan && decisions[plan.id] !== "rejected" ? { path: sofar.path, home: sofar.home, approved } : null} ghost={ghost} />
          {plan && (
            <div className="absolute inset-x-0 bottom-0 flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-slate-500">
              <span><span className="text-teal-300">▲</span> scripted patrol (recorded telemetry)</span>
              <span><span className="text-amber-300">▲</span> response flight (simulated)</span>
            </div>
          )}
        </div>
      </Panel>

      {/* alerts */}
      <Panel className="lg:col-span-3 lg:row-span-2 max-h-[70vh] lg:max-h-none lg:h-0 lg:min-h-full" title={`Alerts · ${alerts.filter((a) => a.status === "raised").length}`}
        right={<label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-500">
          <input type="checkbox" checked={showSuppressed} onChange={(e) => setShowSuppressed(e.target.checked)} className="accent-teal-400" />
          show suppressed</label>}
        bodyClass="overflow-y-auto p-3 space-y-2">
        {alerts.length === 0 ? <Empty>No alerts yet. Press play to start the mission replay.</Empty>
          : alerts.map((a: Alert) => <AlertCard key={a.id} a={a} onFrame={onFrame} compact />)}
      </Panel>

      {/* event log */}
      <Panel className="lg:col-span-9 h-64" title="Agent log" bodyClass="overflow-y-auto"
        right={<span className="text-xs text-slate-500">{log.length} recent sightings</span>}>
        {log.length === 0 ? <Empty>Sightings appear here as frames are processed.</Empty> : (
          <ul className="divide-y divide-ink-800 font-mono text-[12.5px]">
            {log.map((d, i) => (
              <li key={i} className={`flex items-center gap-3 px-4 py-1.5 ${i === 0 ? "bg-ink-800/60" : ""}`}>
                <ClassDot cls={d.cls} />
                <button onClick={() => onFrame(d.frame_id)} className="text-slate-500 hover:text-teal-300">F{d.frame_id}</button>
                <span className="w-12 text-slate-500">{d.entity_id}</span>
                <span className="text-slate-200">{d.summary}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {/* timeline */}
      <div className="lg:col-span-12 rounded-xl border border-ink-700 bg-ink-900 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => { if (idx >= last) setIdx(0); setPlaying(!playing); }}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand px-4 text-sm font-semibold text-ink-950 hover:bg-teal-300">
            {playing ? "❚❚ Pause" : idx === 0 ? "▶ Start mission replay" : idx >= last ? "↺ Replay" : "▶ Resume"}
          </button>
          <button onClick={() => jump(-1)} className="h-9 rounded-lg border border-ink-600 px-3 text-xs text-slate-300 hover:border-brand/50">◀ Prev alert</button>
          <button onClick={() => jump(1)} className="h-9 rounded-lg border border-ink-600 px-3 text-xs text-slate-300 hover:border-brand/50">Next alert ▶</button>
          <div className="flex items-center gap-1 rounded-lg border border-ink-600 p-0.5">
            {SPEEDS.map((s) => (
              <button key={s} onClick={() => setSpeed(s)}
                className={`rounded-md px-2 py-1 font-mono text-xs ${speed === s ? "bg-ink-700 text-white" : "text-slate-400 hover:text-white"}`}>{s}×</button>
            ))}
          </div>
          <span className="ml-auto font-mono text-sm text-slate-300">{hhmm(f.ts)} <span className="text-slate-600">· space to play, ← → to step</span></span>
        </div>
        <Timeline results={results} idx={idx} onSeek={(i) => { setIdx(i); setPlaying(false); }} />
      </div>
    </div>
  );
}

function sevRank(a: Alert) {
  return ["info", "low", "medium", "high", "critical"].indexOf(a.severity);
}

function Timeline({ results, idx, onSeek }: { results: FrameResult[]; idx: number; onSeek: (i: number) => void }) {
  const ref = useRef<SVGSVGElement>(null);
  const t0 = new Date(results[0].frame.ts).getTime();
  const t1 = new Date(results[results.length - 1].frame.ts).getTime();
  const xOf = (ts: string) => ((new Date(ts).getTime() - t0) / (t1 - t0)) * 1000;
  const hours = [] as { x: number; label: string }[];
  const start = new Date(t0); start.setMinutes(0, 0, 0);
  for (let t = start.getTime() + 3600e3; t < t1; t += 3 * 3600e3) {
    const d = new Date(t);
    hours.push({ x: ((t - t0) / (t1 - t0)) * 1000, label: `${String(d.getHours()).padStart(2, "0")}:00` });
  }
  const seek = (clientX: number) => {
    const r = ref.current!.getBoundingClientRect();
    const target = t0 + ((clientX - r.left) / r.width) * (t1 - t0);
    let best = 0, bd = Infinity;
    results.forEach((res, i) => { const d = Math.abs(new Date(res.frame.ts).getTime() - target); if (d < bd) { bd = d; best = i; } });
    onSeek(best);
  };
  return (
    <svg ref={ref} viewBox="0 0 1000 44" preserveAspectRatio="none" className="mt-3 h-12 w-full cursor-pointer select-none"
      onClick={(e) => seek(e.clientX)} role="slider" aria-valuenow={idx} aria-label="Mission timeline">
      <rect x="0" y="14" width="1000" height="16" rx="3" fill="#0f151d" />
      {results.map((r, i) => <rect key={i} x={xOf(r.frame.ts)} y="17" width="0.8" height="10" fill={i <= idx ? "#2dd4bf" : "#2a3644"} opacity={0.5} />)}
      {results.flatMap((r) => r.alerts.filter((a) => a.status === "raised").map((a) => (
        <circle key={a.id} cx={xOf(a.ts)} cy="22" r="3.2" fill={{ critical: "#f43f5e", high: "#f97316", medium: "#facc15", low: "#38bdf8", info: "#94a3b8" }[a.severity]} />
      )))}
      <line x1={xOf(results[idx].frame.ts)} x2={xOf(results[idx].frame.ts)} y1="8" y2="36" stroke="#e2e8f0" strokeWidth="1.5" />
      {hours.map((h) => <text key={h.label + h.x} x={h.x} y="43" fontSize="8" fill="#64748b" textAnchor="middle">{h.label}</text>)}
    </svg>
  );
}
