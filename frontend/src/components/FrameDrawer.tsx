"use client";
import { useEffect } from "react";
import { Alert, Detection, Frame, api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { AlertCard, ClassDot, Empty, Spinner } from "./ui";

type Full = Frame & { detections: Detection[]; alerts: Alert[] };

export function FrameDrawer({ id, onClose, onFrame }: { id: number | null; onClose: () => void; onFrame: (id: number) => void }) {
  const { data, error: err } = useFetch<Full>(id == null ? null : String(id), () => api.frame(id!));
  const f = data ?? null;
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  if (id == null) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]" onClick={onClose}>
      <aside className="slide-in h-full w-full max-w-lg overflow-y-auto border-l border-ink-700 bg-ink-900 p-5" onClick={(e) => e.stopPropagation()}
        role="dialog" aria-label={`Frame ${id}`}>
        <div className="flex items-center justify-between">
          <h2 className="font-mono text-sm text-slate-400">Indexed frame F{id}</h2>
          <div className="flex gap-1">
            <button onClick={() => onFrame(id - 1)} className="rounded border border-ink-600 px-2 py-1 text-xs text-slate-300 hover:border-brand/50">◀</button>
            <button onClick={() => onFrame(id + 1)} className="rounded border border-ink-600 px-2 py-1 text-xs text-slate-300 hover:border-brand/50">▶</button>
            <button onClick={onClose} className="rounded border border-ink-600 px-2 py-1 text-xs text-slate-300 hover:border-brand/50">Close</button>
          </div>
        </div>
        {err ? <Empty>Frame not found.</Empty> : !f ? <Empty><Spinner /></Empty> : (
          <div className="mt-4 space-y-5">
            {f.image && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={f.image} alt={f.description} className="w-full rounded-lg border border-ink-700" />
            )}
            <div>
              <p className="font-mono text-xs text-slate-500">{f.ts.replace("T", " ")} · {f.zone_name}</p>
              <p className="mt-1 text-lg leading-snug text-slate-100">“{f.description}”</p>
              <p className="mt-1 text-[11px] text-slate-500">source: {f.source === "vlm" ? "vision model caption" : "simulated caption"}</p>
            </div>
            <dl className="grid grid-cols-3 gap-2 font-mono text-xs">
              {[["Lat", f.lat?.toFixed(5)], ["Lon", f.lon?.toFixed(5)], ["Alt", `${f.alt_m?.toFixed(0)} m`],
                ["Heading", `${f.heading_deg?.toFixed(0)}°`], ["Battery", `${f.battery_pct?.toFixed(0)}%`], ["Mode", f.mode]].map(([k, v]) => (
                <div key={k} className="rounded-md bg-ink-850 px-2 py-1.5"><dt className="text-slate-500">{k}</dt><dd className="text-slate-200">{v}</dd></div>
              ))}
            </dl>
            <div>
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Structured detections</h3>
              {f.detections.length === 0 ? <p className="mt-1 text-sm text-slate-500">None: patrol frame, indexed for time queries.</p> : (
                <ul className="mt-1.5 space-y-1.5">
                  {f.detections.map((d) => (
                    <li key={d.summary} className="rounded-md border border-ink-700 bg-ink-850 p-2">
                      <div className="flex items-center gap-2 text-sm text-slate-200"><ClassDot cls={d.cls} />
                        <span className="font-mono text-slate-400">{d.entity_id}</span>{d.summary}</div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {(["cls", "type", "color", "make", "model", "plate", "attire", "action", "cues"] as const).map((k) => d[k] ? (
                          <span key={k} className="rounded bg-ink-800 px-1.5 py-0.5 text-[11px] text-slate-400">{k}: <span className="text-slate-200">{d[k]}</span></span>
                        ) : null)}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {f.alerts.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Alerts on this frame</h3>
                {f.alerts.map((a) => <AlertCard key={a.id} a={a} />)}
              </div>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
