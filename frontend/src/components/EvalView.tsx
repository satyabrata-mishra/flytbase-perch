"use client";
import { Mission, RobustScore, RobustSet, api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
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
        <p className="text-slate-400">Caveat: the captions above are scripted, so these scores are in-distribution. The robustness test
          below re-scores the same mission on captions written in other words. 66 automated tests (pytest) cover perception, memory,
          rules, plain-English rules, incidents, response flights and the API.</p>
      </Panel>
      <Robustness />
    </div>
  );
}

function Robustness() {
  const rows = useFetch<RobustSet[]>("robustness", api.robustness).data;
  if (!rows?.length) return null;
  const cols: [keyof RobustScore, string][] = [
    ["perception_recall", "Objects found"], ["identity_accuracy", "Identity"],
    ["alert_precision", "Alert precision"], ["alert_recall", "Alert recall"],
  ];
  const tone = (v: number) => (v >= 0.95 ? "text-emerald-300" : v >= 0.8 ? "text-amber-200" : "text-rose-300");
  return (
    <Panel title="Robustness: same mission, captions in other words" bodyClass="p-4 space-y-3 text-sm">
      <p className="text-slate-400">The 57 frames that contain objects were re-captioned; timestamps, zones and ground truth stay the same.
        The AI layer is off, so this measures the deterministic perception → memory → rules core alone.
        <span className="text-slate-300"> Before → after</span> shows the parser fixes; the last row was never used for tuning.</p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-left">
          <thead className="text-xs text-slate-500">
            <tr><th className="py-1.5 pr-3 font-medium">Caption set</th><th className="pr-3 font-medium">Role</th>
              {cols.map(([, l]) => <th key={l} className="pr-3 font-medium">{l}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={`border-t border-ink-700 ${r.id.endsWith("terse") ? "bg-brand/[0.06]" : ""}`}>
                <td className="py-2 pr-3 text-slate-200">{r.label}<div className="text-xs text-slate-500">written by {r.author}</div></td>
                <td className="pr-3 text-xs text-slate-400">{r.role}</td>
                {cols.map(([k]) => (
                  <td key={k} className="pr-3 tabular-nums">
                    {r.before && <span className={`${tone(r.before[k])} opacity-70`}>{pct(r.before[k])} → </span>}
                    <span className={`font-semibold ${tone(r.after[k])}`}>{pct(r.after[k])}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-slate-400">What broke first: &ldquo;car park&rdquo; read as a car (7 false alerts), unknown synonyms
        (&ldquo;gray&rdquo;, &ldquo;high-visibility&rdquo;, &ldquo;lorry&rdquo;, &ldquo;someone&rdquo;), &ldquo;fire out, no smoke left&rdquo;
        still raising a fire alarm, and a Unicode hyphen in &ldquo;F‑150&rdquo; splitting one pickup into two. Still open on the
        held-out terse set: shorthand like &ldquo;Man grey hoodie&rdquo; (no &ldquo;in&rdquo;) splits identities and causes one duplicate
        alert, though no alert is missed. Next step: an LLM extractor as a fallback when the parser finds a person with no attire.</p>
    </Panel>
  );
}
