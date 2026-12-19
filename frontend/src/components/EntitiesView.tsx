"use client";
import { useMemo, useState } from "react";
import { Entity, Mission, api, hhmm } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { AlertCard, ClassDot, Empty, Panel, Spinner } from "./ui";

const CLS_LABEL: Record<string, string> = { vehicle: "Vehicles", person: "People", animal: "Animals", hazard: "Hazards" };

export function EntitiesView({ mission, onFrame }: { mission: Mission; onFrame: (id: number) => void }) {
  const [sel, setSel] = useState<string>("V-03");
  const list = useFetch<Entity[]>("all", api.entities).data ?? null;
  const detail = useFetch<Entity>(sel, () => api.entity(sel)).data ?? null;

  const t0 = new Date(mission.start).getTime(), t1 = new Date(mission.end).getTime();
  const pos = (ts: string) => `${((new Date(ts).getTime() - t0) / (t1 - t0)) * 100}%`;
  const groups = useMemo(() => {
    const g: Record<string, Entity[]> = {};
    list?.forEach((e) => (g[e.cls] ??= []).push(e));
    return g;
  }, [list]);

  return (
    <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-12">
      <Panel className="h-[60vh] lg:col-span-5 lg:h-[78vh]" title={`Entity memory · ${list?.length ?? "…"} tracked`} bodyClass="overflow-y-auto p-3 space-y-4">
        {!list ? <Empty><Spinner /></Empty> : Object.entries(groups).map(([cls, ents]) => (
          <div key={cls}>
            <h3 className="mb-1.5 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <ClassDot cls={cls} />{CLS_LABEL[cls] ?? cls}</h3>
            <div className="space-y-1.5">
              {ents.map((e) => (
                <button key={e.id} onClick={() => setSel(e.id)}
                  className={`w-full rounded-lg border p-2.5 text-left transition-colors ${sel === e.id ? "border-brand/50 bg-brand/[0.06]" : "border-ink-700 bg-ink-850 hover:border-ink-600"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm text-slate-100"><span className="font-mono text-slate-400">{e.id}</span> {e.label.split(" · ")[1]}</span>
                    {e.known_label
                      ? <span className="rounded bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-300 ring-1 ring-inset ring-emerald-500/30">allowlisted</span>
                      : <span className="rounded bg-ink-800 px-1.5 py-0.5 text-[10px] text-slate-400 ring-1 ring-inset ring-ink-600">unknown</span>}
                  </div>
                  <div className="relative mt-2 h-2 rounded-full bg-ink-800">
                    {e.visits.map((v, i) => (
                      <span key={i} className="absolute top-0 h-2 min-w-1 rounded-full bg-sky-400/70"
                        style={{ left: pos(v.start), width: `calc(${pos(v.end)} - ${pos(v.start)})` }} />
                    ))}
                  </div>
                  <div className="mt-1 flex justify-between text-[11px] text-slate-500">
                    <span>{e.sightings} sightings · {e.visits.length} visit{e.visits.length === 1 ? "" : "s"}</span>
                    <span className="font-mono">{hhmm(e.first_seen)}–{hhmm(e.last_seen)}</span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        ))}
      </Panel>

      <Panel className="h-[70vh] lg:col-span-7 lg:h-[78vh]" title="Entity history" bodyClass="overflow-y-auto p-4">
        {!detail ? <Empty><Spinner /></Empty> : (
          <div className="space-y-5">
            <div>
              <p className="font-mono text-xs text-slate-500">{detail.id}</p>
              <h3 className="text-xl font-semibold text-slate-100">{detail.label.split(" · ")[1]}</h3>
              <p className="mt-1 text-sm text-slate-400">
                {detail.known_label ? `Allowlist: ${detail.known_label}` : "Not on the allowlist"} · zones: {detail.zones.join(", ")}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {Object.entries(detail.attrs).map(([k, v]) => (
                  <span key={k} className="rounded bg-ink-800 px-2 py-0.5 text-xs text-slate-300"><span className="text-slate-500">{k}</span> {v}</span>
                ))}
              </div>
            </div>
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Visits</h4>
              <ul className="mt-1.5 space-y-1">
                {detail.visits.map((v, i) => (
                  <li key={i} className="font-mono text-sm text-slate-300">#{i + 1} {v.start.slice(5, 10)} {hhmm(v.start)} → {hhmm(v.end)}
                    {v.entered && <span className="ml-2 text-xs text-slate-500">entered via gate</span>}</li>
                ))}
              </ul>
            </div>
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Sightings</h4>
              <ol className="mt-1.5 border-l border-ink-700">
                {detail.detections?.map((d) => (
                  <li key={d.frame_id + d.summary} className="relative py-1 pl-4">
                    <span className="absolute -left-[3px] top-2.5 h-1.5 w-1.5 rounded-full bg-slate-500" />
                    <button onClick={() => onFrame(d.frame_id)} className="mr-2 font-mono text-xs text-slate-500 hover:text-teal-300">F{d.frame_id}</button>
                    <span className="text-sm text-slate-200">{d.summary}</span>
                  </li>
                ))}
              </ol>
            </div>
            {!!detail.alerts?.length && (
              <div className="space-y-2">
                <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Alerts involving {detail.id}</h4>
                {detail.alerts.map((a) => <AlertCard key={a.id} a={a} onFrame={onFrame} compact />)}
              </div>
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}
