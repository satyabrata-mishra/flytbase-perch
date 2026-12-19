"use client";
import { useState } from "react";
import { API, Alert, FrameResult, Incident, ResponsePlan, hhmm } from "@/lib/api";
import { ResponseCard } from "./ResponseCard";
import { AlertCard, Chip, ClassDot, Empty, Panel, SeverityBadge, Spinner } from "./ui";

const PRESETS: Record<string, string> = {
  "Night intruder": `01:12 | main_gate | Person in black hoodie climbing over the main gate
01:14 | parking | Person in black hoodie walking across the parking lot
01:16 | substation | Person in black hoodie at the substation fence, cutting the lock
01:19 | substation | Person in black hoodie still at the substation, looking around`,
  "Tailgating truck": `08:58 | main_gate | White Isuzu box truck entering through the main gate
08:58 | main_gate | Red Tata truck entering through the main gate right behind the box truck
09:05 | loading_bay | Red Tata truck parked at the loading bay, engine running
21:40 | main_gate | Red Tata truck entering through the main gate with headlights off
21:43 | loading_bay | Red Tata truck parked at the loading bay, engine off
21:52 | loading_bay | Red Tata truck still idle at the loading bay`,
  "Fire at night": `02:30 | warehouse_door | Thick smoke coming from under the warehouse door
02:32 | warehouse_door | Flames visible through the warehouse door window
02:35 | warehouse_door | Security guard in black uniform spraying a fire extinguisher at the door`,
  "Routine day (no alerts)": `07:44 | main_gate | Silver Toyota Corolla entering through the main gate
07:47 | parking | Woman in hi-vis vest walking towards the office
09:20 | main_gate | White Isuzu box truck entering through the main gate
12:30 | main_gate | Courier in brown uniform at the main gate holding a parcel`,
};

export function ScenarioView({ onFrameText }: { onFrameText?: string }) {
  const [text, setText] = useState(onFrameText ?? PRESETS["Night intruder"]);
  const [out, setOut] = useState<FrameResult[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [incs, setIncs] = useState<Incident[]>([]);
  const [plans, setPlans] = useState<ResponsePlan[]>([]);

  const run = async () => {
    setOut([]); setIncs([]); setPlans([]); setErr(null); setBusy(true);
    try {
      const r = await fetch(API + "/api/scenario", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
      });
      if (!r.ok || !r.body) throw new Error((await r.json().catch(() => ({}))).detail ?? `Error ${r.status}`);
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() ?? "";
        for (const p of parts) {
          const data = JSON.parse(p.replace(/^data: /, ""));
          if (data.incidents) setIncs(data.incidents);
          // Scenario plans get their own ids, so approving one never approves a mission plan.
          else if (data.responses) setPlans(data.responses.map((x: ResponsePlan) => ({ ...x, id: `SCN-${x.id}-${Date.now()}` })));
          else if (!data.done) setOut((o) => [...o, data]);
        }
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  };

  const alerts: Alert[] = out.flatMap((r) => r.alerts).reverse();
  return (
    <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-12">
      <Panel className="lg:col-span-5 lg:h-[76vh]" title="Scenario lab: run the live pipeline on your own frames" bodyClass="flex flex-col gap-3 p-4">
        <p className="text-sm text-slate-400">One frame per line: <span className="font-mono text-slate-300">HH:MM | zone | caption</span>.
          Each frame goes through perception → memory → rules → triage as it arrives.</p>
        <div className="flex flex-wrap gap-1.5">
          {Object.keys(PRESETS).map((k) => <Chip key={k} active={text === PRESETS[k]} onClick={() => setText(PRESETS[k])}>{k}</Chip>)}
        </div>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={12} spellCheck={false}
          className="min-h-48 flex-1 rounded-lg border border-ink-600 bg-ink-950 p-3 font-mono text-[12.5px] leading-relaxed text-slate-200 outline-none focus:border-brand/60" />
        <p className="text-[11px] text-slate-500">Zones: main_gate, parking, garage, office, loading_bay, warehouse_door, substation, north_fence</p>
        <button onClick={run} disabled={busy || !text.trim()}
          className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-brand text-sm font-semibold text-ink-950 disabled:opacity-50">
          {busy ? <><Spinner /> Processing frames…</> : "▶ Run through agent"}
        </button>
        {err && <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">{err}</p>}
      </Panel>
      <Panel className="h-[60vh] lg:col-span-4 lg:h-[76vh]" title={`Agent log · ${out.length} frames`} bodyClass="overflow-y-auto p-3 space-y-2">
        {out.length === 0 ? <Empty>{busy ? <Spinner /> : "Results stream in here, frame by frame."}</Empty> : out.map((r) => (
          <div key={r.frame.id} className="slide-in rounded-lg border border-ink-700 bg-ink-850 p-2.5">
            <p className="font-mono text-[11px] text-slate-500">F{r.frame.id} · {r.frame.ts.slice(11, 16)} · {r.frame.zone_name}</p>
            <p className="mt-0.5 text-sm text-slate-300">“{r.frame.description}”</p>
            {r.detections.map((d, i) => (
              <p key={i} className="mt-1 flex items-center gap-1.5 text-xs text-slate-200"><ClassDot cls={d.cls} />
                <span className="font-mono text-slate-500">{d.entity_id}</span>{d.summary}</p>
            ))}
            {r.detections.length === 0 && <p className="mt-1 text-xs text-slate-600">No objects recognised.</p>}
          </div>
        ))}
      </Panel>
      <Panel className="h-[60vh] lg:col-span-3 lg:h-[76vh]" title={`Alerts · ${alerts.filter((a) => a.status === "raised").length}`} bodyClass="overflow-y-auto p-3 space-y-2">
        {incs.map((i) => (
          <div key={i.id} className="rounded-lg border border-brand/30 bg-brand/[0.05] p-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-teal-300/80">Incident {i.id.slice(4)}</span>
              <SeverityBadge severity={i.severity} />
            </div>
            <p className="mt-1 text-sm text-slate-100">{i.title}</p>
            <p className="mt-0.5 text-[11px] text-slate-400">{hhmm(i.start)}–{hhmm(i.end)} · {i.alert_ids.length} alert{i.alert_ids.length === 1 ? "" : "s"} grouped</p>
          </div>
        ))}
        {plans.map((p) => <ResponseCard key={p.id} plan={p} compact />)}
        {alerts.length === 0 ? <Empty>{out.length && !busy ? "No alerts: the agent judged this activity routine." : "Alerts appear here."}</Empty>
          : alerts.map((a) => <AlertCard key={`${a.id}-${a.rule_id}`} a={a} compact />)}
      </Panel>
    </div>
  );
}
