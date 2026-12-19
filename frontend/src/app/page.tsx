"use client";
import { useCallback, useState } from "react";
import { FrameResult, Mission, api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { ReplayView } from "@/components/ReplayView";
import { IndexView } from "@/components/IndexView";
import { EntitiesView } from "@/components/EntitiesView";
import { AskView } from "@/components/AskView";
import { ScenarioView } from "@/components/ScenarioView";
import { EvalView } from "@/components/EvalView";
import { IncidentsView } from "@/components/IncidentsView";
import { RulesView } from "@/components/RulesView";
import { FrameDrawer } from "@/components/FrameDrawer";
import { Spinner } from "@/components/ui";

const TABS = [
  ["replay", "Mission replay"], ["incidents", "Incidents"], ["index", "Frame index"], ["entities", "Entity memory"],
  ["ask", "Ask Perch"], ["rules", "Rules"], ["scenario", "Scenario lab"], ["eval", "Evaluation"],
] as const;
type Tab = (typeof TABS)[number][0];

export default function Home() {
  const [tab, setTab] = useState<Tab>("replay");
  const [frame, setFrame] = useState<number | null>(null);
  const [attempt, setAttempt] = useState(0);
  const openFrame = useCallback((id: number) => setFrame(id), []);
  const closeFrame = useCallback(() => setFrame(null), []);
  const load = () => setAttempt((a) => a + 1);
  const { data, error: err } = useFetch<[Mission, FrameResult[]]>(`load-${attempt}`,
    () => Promise.all([api.mission(), api.replay()]));
  const [mission, results] = data ?? [null, null];

  if (err) return (
    <main className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
      <p className="text-slate-300">Could not reach the Perch agent.</p>
      <p className="max-w-md font-mono text-xs text-slate-500">{err}</p>
      <button onClick={load} className="rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-ink-950">Retry</button>
    </main>
  );
  if (!mission || !results) return (
    <main className="flex flex-1 flex-col items-center justify-center gap-3">
      <Spinner />
      <p className="text-sm text-slate-400">Waking the drone: processing 24 h of telemetry and video…</p>
    </main>
  );

  const s = mission.stats;
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[1680px] flex-col gap-3 p-3 md:p-4">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex items-center gap-2.5">
          <Logo />
          <div>
            <h1 className="text-base font-semibold leading-tight text-slate-50">Perch <span className="font-normal text-slate-500">· drone security analyst</span></h1>
            <p className="text-xs text-slate-500">{mission.site.name} · {mission.start.slice(0, 10)} 06:00 → {mission.end.slice(0, 10)} 06:00</p>
          </div>
        </div>
        <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
          {[["frames indexed", s.frames], ["entities", s.entities], ["alerts", s.alerts_raised], ["suppressed", s.alerts_suppressed]].map(([k, v]) => (
            <div key={k} className="flex items-baseline gap-1.5"><dd className="font-mono text-sm text-slate-100">{v}</dd><dt className="text-slate-500">{k}</dt></div>
          ))}
        </dl>
        <span className={`ml-auto inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] ring-1 ring-inset ${mission.llm_live ? "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30" : "bg-ink-800 text-slate-400 ring-ink-600"}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${mission.llm_live ? "bg-emerald-400" : "bg-slate-500"}`} />
          {mission.llm_live ? `AI live: ${mission.llm_name ?? "LLM"}` : "Offline mode (cached AI output)"}
        </span>
      </header>

      <div className="rounded-xl border border-ink-700 bg-gradient-to-r from-brand/[0.07] to-transparent px-4 py-2.5">
        <p className="text-sm text-slate-200"><span className="mr-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-teal-300/80">Mission summary</span>
          {mission.summary.summary}</p>
      </div>

      <nav className="flex gap-1 overflow-x-auto border-b border-ink-700" role="tablist">
        {TABS.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
            className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm transition-colors ${tab === id ? "border-brand text-slate-50" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
            {label}
          </button>
        ))}
      </nav>

      <div className="flex flex-1 flex-col">
        {tab === "replay" && <ReplayView mission={mission} results={results} onFrame={openFrame} />}
        {tab === "incidents" && <IncidentsView mission={mission} onFrame={openFrame} />}
        {tab === "index" && <IndexView mission={mission} onFrame={openFrame} />}
        {tab === "entities" && <EntitiesView mission={mission} onFrame={openFrame} />}
        {tab === "ask" && <AskView onFrame={openFrame} llmLive={mission.llm_live} llmName={mission.llm_name} />}
        {tab === "rules" && <RulesView mission={mission} onFrame={openFrame} />}
        {tab === "scenario" && <ScenarioView />}
        {tab === "eval" && <EvalView mission={mission} />}
      </div>
      <FrameDrawer id={frame} onClose={closeFrame} onFrame={openFrame} />
    </main>
  );
}

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="h-8 w-8" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#0f151d" stroke="#1c2633" />
      <circle cx="16" cy="16" r="9" fill="none" stroke="#2dd4bf" strokeOpacity=".35" />
      <path d="M16 9.5 L20.5 20 L16 17.6 L11.5 20 Z" fill="#2dd4bf" />
    </svg>
  );
}
