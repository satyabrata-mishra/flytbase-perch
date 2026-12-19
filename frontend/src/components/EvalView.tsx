"use client";
import { Mission } from "@/lib/api";
import { Panel } from "./ui";

const pct = (x: number) => `${Math.round(x * 100)}%`;

export function EvalView({ mission }: { mission: Mission }) {
  const e = mission.evaluation;
  const cards = [
    { k: "Alert precision", v: pct(e.alerts.precision), d: `${e.alerts.raised} raised, ${e.alerts.false_alarms.length} false alarms` },
    { k: "Alert recall", v: pct(e.alerts.recall), d: `${e.alerts.expected - e.alerts.missed.length} of ${e.alerts.expected} expected alerts` },
    { k: "Perception recall", v: pct(e.perception.recall), d: `${e.perception.true_positives} objects, ${e.perception.false_negatives} missed` },
    { k: "Perception precision", v: pct(e.perception.precision), d: `${e.perception.false_positives} spurious detections` },
    { k: "Identity accuracy", v: pct(e.identity.accuracy), d: `${e.identity.objects} real objects → entity ids` },
    { k: "Suppressed (routine)", v: String(e.alerts.suppressed), d: "known staff & deliveries in schedule" },
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((c) => (
          <div key={c.k} className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <p className="text-xs text-slate-500">{c.k}</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums text-slate-100">{c.v}</p>
            <p className="mt-1 text-xs text-slate-500">{c.d}</p>
          </div>
        ))}
      </div>
      <Panel title="How this is measured" bodyClass="p-4 text-sm leading-relaxed text-slate-300 space-y-2">
        <p>Every simulated frame carries hidden <b>ground truth</b> (the objects in it and their real identity). The agent never sees it.
          After the mission runs, the harness compares the agent&apos;s output with it:</p>
        <ul className="list-disc space-y-1 pl-5 text-slate-400">
          <li><b className="text-slate-300">Perception:</b> each true object must be detected with the right class and identifying attributes (colour + type, or attire).</li>
          <li><b className="text-slate-300">Identity:</b> each real object must map to exactly one entity id: no splits (one truck, two ids) and no merges.</li>
          <li><b className="text-slate-300">Alerts:</b> each expected alert (rule + time window) must be raised; any other raised alert counts as a false alarm.
            The scenario includes deliberate near-misses: a courier waiting 3 min at noon, the night guard at the warehouse door, the daily delivery truck.</li>
        </ul>
        <p className="text-slate-400">Caveat: the captions are scripted, so these scores are in-distribution. A robustness test on reworded
          captions is the next step. 51 automated tests (pytest) cover perception, memory, rules, plain-English rules, incidents and the API.</p>
      </Panel>
    </div>
  );
}
