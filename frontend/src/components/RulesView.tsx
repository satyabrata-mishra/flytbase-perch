"use client";
import { useState } from "react";
import { Mission, RuleDef, RuleDraft, RuleList, api, hhmm } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { Chip, Empty, Panel, SeverityBadge, Spinner } from "./ui";

// Cached on the server, so these work even when the free-tier AI quota is used up.
const EXAMPLES = [
  "Alert me if any vehicle stays at the loading bay for more than 5 minutes after 9 pm",
  "Warn me when anyone in a hoodie is on site at night",
  "Tell me whenever an animal goes near the fence or the substation",
];

export function RulesView({ mission, onFrame }: { mission: Mission; onFrame: (id: number) => void }) {
  const [text, setText] = useState(EXAMPLES[0]);
  const [res, setRes] = useState<RuleDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const fetched = useFetch<RuleList>("rules", api.rules).data ?? null;
  const [listOverride, setList] = useState<RuleList | null>(null);
  const list = listOverride ?? fetched;
  const activeIds = new Set(list?.custom.map((r) => r.id));

  const draft = async (t = text) => {
    setText(t); setBusy(true); setErr(null); setRes(null);
    try { setRes(await api.draftRule(t)); } catch (e) { setErr(String((e as Error).message ?? e)); }
    finally { setBusy(false); }
  };
  const act = async (fn: () => Promise<RuleList>) => {
    try { setList(await fn()); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };

  return (
    <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-12">
      <Panel className="lg:col-span-5 lg:h-[78vh]" title="Write a rule in plain English" bodyClass="flex flex-col gap-3 overflow-y-auto p-4">
        <p className="text-sm text-slate-400">
          The AI translates your sentence into a rule. Perch then checks every condition against what its engine
          understands, reads the rule back to you, and replays today&apos;s mission to show where it would have fired.
          The AI never decides whether an alert fires.
        </p>
        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((e) => (
            <Chip key={e} onClick={() => draft(e)} active={text === e} title="Cached example">{e.length > 46 ? e.slice(0, 44) + "…" : e}</Chip>
          ))}
        </div>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={400}
          aria-label="Rule request"
          className="w-full resize-none rounded-lg border border-ink-600 bg-ink-850 p-3 text-sm text-slate-100 outline-none focus:border-brand/60" />
        <button onClick={() => draft()} disabled={busy || text.trim().length < 5}
          className="rounded-lg bg-brand px-4 py-2.5 text-sm font-semibold text-ink-950 transition-opacity disabled:opacity-50">
          {busy ? "Drafting and testing…" : "Draft rule"}</button>
        {err && <p className="rounded-lg bg-rose-500/10 px-3 py-2 text-sm text-rose-300 ring-1 ring-inset ring-rose-500/30">{err}</p>}

        <section className="mt-1">
          <H>Active custom rules · {list?.custom.length ?? 0}</H>
          {!list?.custom.length ? <p className="text-sm text-slate-500">None yet. Activated rules also run in the Scenario lab.</p>
            : list.custom.map((r) => (
              <div key={r.id} className="mb-1.5 flex items-start justify-between gap-2 rounded-lg border border-brand/30 bg-brand/[0.05] p-2.5">
                <div>
                  <p className="text-sm text-slate-100">{r.name} <SeverityBadge severity={r.severity} /></p>
                  <p className="mt-0.5 text-xs text-slate-400">{r.readback?.join(" · ")}</p>
                </div>
                <button onClick={() => act(() => api.deleteRule(r.id))} className="text-xs text-slate-400 hover:text-rose-300">Remove</button>
              </div>
            ))}
        </section>
        <details className="rounded-lg border border-ink-700 bg-ink-850 px-3 py-2">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wider text-slate-400">
            Built-in rules · {list?.builtin.length ?? "…"}</summary>
          <ul className="mt-2 space-y-2">
            {list?.builtin.map((r) => (
              <li key={r.id} className="text-sm">
                <span className="text-slate-200">{r.name}</span> <SeverityBadge severity={r.severity} muted />
                <p className="text-xs text-slate-500">{r.readback?.join(" · ")}</p>
              </li>
            ))}
          </ul>
        </details>
      </Panel>

      <Panel className="lg:col-span-7 lg:h-[78vh]" title="Draft, check, test" bodyClass="overflow-y-auto p-4">
        {busy ? <Empty><Spinner /></Empty>
          : !res ? <Empty>Pick an example or write your own rule, then press Draft rule.</Empty>
          : <Result res={res} mission={mission} onFrame={onFrame} active={!!res.rule && activeIds.has(res.rule.id)}
              onActivate={(r) => act(() => api.activateRule(r))} />}
      </Panel>
    </div>
  );
}

function Result({ res, mission, onFrame, active, onActivate }: {
  res: RuleDraft; mission: Mission; onFrame: (id: number) => void; active: boolean; onActivate: (r: RuleDef) => void;
}) {
  if (!res.ok) return (
    <div className="space-y-4">
      <Step n={1} title="AI draft" ok />
      <Step n={2} title="Validator rejected the draft" ok={false} />
      <ul className="space-y-1 rounded-lg bg-rose-500/10 p-3 text-sm text-rose-200 ring-1 ring-inset ring-rose-500/30">
        {res.errors?.map((e, i) => <li key={i}>· {e}</li>)}
      </ul>
      <p className="text-sm text-slate-400">Nothing was activated. Rephrase the request using the zones and objects Perch knows.</p>
      <pre className="overflow-x-auto rounded-lg bg-ink-850 p-3 text-xs text-slate-400">{JSON.stringify(res.draft?.when, null, 2)}</pre>
    </div>
  );
  const r = res.rule!, t = res.test!;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold text-slate-50">{r.name}</h2>
        <SeverityBadge severity={r.severity} />
        <span className="font-mono text-xs text-slate-500">{r.id}</span>
      </div>

      <section>
        <Step n={1} title={`AI draft · ${mission.llm_name ?? "LLM"}`} ok />
        <p className="ml-7 text-sm text-slate-300">{res.explanation}</p>
        {!!res.assumptions?.length && (
          <ul className="ml-7 mt-1.5 space-y-0.5 text-sm text-amber-200/90">
            {res.assumptions.map((a, i) => <li key={i}>Assumed: {a}</li>)}</ul>)}
        {!!res.unsupported?.length && (
          <ul className="ml-7 mt-1.5 space-y-0.5 text-sm text-rose-300">
            {res.unsupported.map((a, i) => <li key={i}>Cannot express: {a}</li>)}</ul>)}
      </section>

      <section>
        <Step n={2} title="Validator: every condition understood. Perch will alert on" ok />
        <div className="ml-7 flex flex-wrap gap-1.5">
          {res.readback?.map((x, i) => (
            <span key={i} className="rounded-md border border-teal-400/30 bg-teal-400/[0.07] px-2 py-1 text-sm text-teal-100">{x}</span>
          ))}
        </div>
        <p className="ml-7 mt-1.5 text-xs text-slate-500">Generated from the rule itself, not from the AI&apos;s explanation.</p>
      </section>

      <section>
        <Step n={3} title={`Test run on today's mission · ${t.count === 0 ? "would not have fired" : `would have fired ${t.count} time${t.count === 1 ? "" : "s"}`}`} ok={t.count > 0} neutral={t.count === 0} />
        {t.count === 0 ? <p className="ml-7 text-sm text-slate-400">No frame in the 24 h mission matches. The rule may still be right; try it in the Scenario lab.</p>
          : <ul className="ml-7 space-y-1.5">
            {t.hits.map((h, i) => (
              <li key={i} className="rounded-lg border border-ink-700 bg-ink-850 p-2.5 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-slate-500">{hhmm(h.ts)}</span>
                  <button onClick={() => onFrame(h.frame_id)}
                    className="rounded border border-brand/40 bg-brand/10 px-1 font-mono text-[11px] text-teal-200 hover:bg-brand/20">F{h.frame_id}</button>
                  <span className="text-slate-100">{h.message}</span>
                </div>
                <p className="mt-1 text-xs text-slate-400">&ldquo;{h.description}&rdquo;</p>
              </li>
            ))}
          </ul>}
      </section>

      <section>
        <Step n={4} title="Activate" ok={active} neutral={!active} />
        <div className="ml-7 flex flex-wrap items-center gap-3">
          <button onClick={() => onActivate(r)} disabled={active}
            className="rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-ink-950 disabled:opacity-50">
            {active ? "Active" : "Activate rule"}</button>
          <span className="text-xs text-slate-500">Runs in the Scenario lab for this session. Copy the YAML into rules.yaml to keep it.</span>
        </div>
        <details className="ml-7 mt-2">
          <summary className="cursor-pointer text-xs text-slate-400">Rule as YAML</summary>
          <pre className="mt-1.5 overflow-x-auto rounded-lg bg-ink-850 p-3 text-xs text-slate-300">{res.yaml}</pre>
        </details>
      </section>
    </div>
  );
}

function Step({ n, title, ok, neutral = false }: { n: number; title: string; ok: boolean; neutral?: boolean }) {
  const c = neutral ? "bg-ink-700 text-slate-300" : ok ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300";
  return (
    <h3 className="mb-2 flex items-center gap-2 text-sm font-medium text-slate-200">
      <span className={`flex h-5 w-5 items-center justify-center rounded-full text-[11px] ${c}`}>{neutral ? n : ok ? "✓" : "✕"}</span>
      {title}
    </h3>
  );
}

function H({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{children}</h3>;
}
