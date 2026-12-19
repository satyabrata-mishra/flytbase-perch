"use client";
import { useState } from "react";
import { FrameRow, Mission, api, hhmm } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { Chip, ClassDot, Empty, Panel, Spinner } from "./ui";

const PRESETS: { label: string; q: Record<string, string> }[] = [
  { label: "Show all truck events", q: { obj: "truck" } },
  { label: "People after 22:00", q: { obj: "person", start: "2026-12-17T22:00", end: "2026-12-18T06:00" } },
  { label: "Main gate, overnight", q: { zone: "main_gate", start: "2026-12-17T20:00", end: "2026-12-18T06:00" } },
  { label: "Entity V-03 (blue F150)", q: { entity: "V-03" } },
  { label: "Text: “smoke”", q: { q: "smoke" } },
];
const OBJECTS = ["", "truck", "car", "vehicle", "person", "animal", "fire", "smoke"];

export function IndexView({ mission, onFrame }: { mission: Mission; onFrame: (id: number) => void }) {
  const [f, setF] = useState<Record<string, string>>({ obj: "truck" });
  const [onlyHits, setOnlyHits] = useState(true);
  const { data, error: err } = useFetch<FrameRow[]>(JSON.stringify(f), () => api.frames({ ...f, limit: "1000" }));
  const rows = data ?? null;

  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v }));
  const shown = rows?.filter((r) => !onlyHits || r.detections.length > 0 || Object.keys(f).some((k) => f[k] && k !== "obj")) ?? [];
  const input = "h-9 rounded-lg border border-ink-600 bg-ink-850 px-2.5 text-sm text-slate-200 outline-none focus:border-brand/60";

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <Panel bodyClass="p-4 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Object">
            <select className={input} value={f.obj ?? ""} onChange={(e) => set("obj", e.target.value)}>
              {OBJECTS.map((o) => <option key={o} value={o}>{o || "any"}</option>)}
            </select>
          </Field>
          <Field label="Zone">
            <select className={input} value={f.zone ?? ""} onChange={(e) => set("zone", e.target.value)}>
              <option value="">any</option>
              {mission.site.zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
            </select>
          </Field>
          <Field label="From">
            <input type="datetime-local" className={input} value={f.start ?? ""} onChange={(e) => set("start", e.target.value)} />
          </Field>
          <Field label="To">
            <input type="datetime-local" className={input} value={f.end ?? ""} onChange={(e) => set("end", e.target.value)} />
          </Field>
          <Field label="Full-text search">
            <input className={`${input} w-56`} placeholder="e.g. headlights, handle, parcel" value={f.q ?? ""}
              onChange={(e) => set("q", e.target.value)} />
          </Field>
          <button onClick={() => setF({})} className="h-9 rounded-lg border border-ink-600 px-3 text-xs text-slate-400 hover:text-white">Clear</button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-500">Try:</span>
          {PRESETS.map((p) => <Chip key={p.label} onClick={() => setF(p.q)} active={JSON.stringify(p.q) === JSON.stringify(f)}>{p.label}</Chip>)}
        </div>
      </Panel>

      <Panel className="h-[70vh]" title={rows ? `${shown.length} indexed frames` : "Querying index"}
        right={<label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-500">
          <input type="checkbox" className="accent-teal-400" checked={onlyHits} onChange={(e) => setOnlyHits(e.target.checked)} />
          hide empty patrol frames</label>}
        bodyClass="overflow-auto">
        {err ? <Empty>Could not query the index: {err}</Empty>
          : !rows ? <Empty><Spinner /></Empty>
            : shown.length === 0 ? <Empty>No frames match. Widen the time range or clear a filter.</Empty> : (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-ink-900 text-left text-[11px] uppercase tracking-wider text-slate-500">
                  <tr><th className="px-4 py-2 font-medium">Frame</th><th className="px-2 py-2 font-medium">Time</th>
                    <th className="px-2 py-2 font-medium">Zone</th><th className="px-2 py-2 font-medium">Description</th>
                    <th className="px-2 py-2 font-medium">Objects</th><th className="px-4 py-2 font-medium">Telemetry</th></tr>
                </thead>
                <tbody className="divide-y divide-ink-800">
                  {shown.map((r) => (
                    <tr key={r.id} onClick={() => onFrame(r.id)} className="cursor-pointer hover:bg-ink-850">
                      <td className="px-4 py-2 font-mono text-xs text-slate-400">
                        {r.has_alert && <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-rose-500" />}F{r.id}</td>
                      <td className="px-2 py-2 font-mono text-xs text-slate-300">{r.ts.slice(5, 10)} {hhmm(r.ts)}</td>
                      <td className="whitespace-nowrap px-2 py-2 text-xs text-slate-400">{r.zone_name}</td>
                      <td className="px-2 py-2 text-slate-200">{r.description}</td>
                      <td className="px-2 py-2"><div className="flex flex-wrap gap-1">
                        {r.detections.map((d, i) => (
                          <span key={i} className="inline-flex items-center gap-1 rounded bg-ink-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                            <ClassDot cls={d.cls} />{d.entity_id}</span>))}
                      </div></td>
                      <td className="whitespace-nowrap px-4 py-2 font-mono text-[11px] text-slate-500">
                        {r.alt_m?.toFixed(0)} m · {r.battery_pct?.toFixed(0)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
      </Panel>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex flex-col gap-1"><span className="text-[11px] text-slate-500">{label}</span>{children}</label>;
}
