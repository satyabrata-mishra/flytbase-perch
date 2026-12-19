"use client";
import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { AskResult, api } from "@/lib/api";
import { Chip, Panel, Spinner } from "./ui";

const SUGGESTED = [
  "What objects were in the video?",
  "Show all truck events",
  "What happened overnight?",
  "When did the blue F150 first show up, and what did its driver do later?",
  "Was anyone at the main gate after midnight?",
  "Which alerts were suppressed and why?",
];

type Msg = { role: "user"; text: string } | { role: "agent"; res: AskResult } | { role: "error"; text: string };

export function AskView({ onFrame, llmLive, llmName }: { onFrame: (id: number) => void; llmLive: boolean; llmName?: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  const send = async (question: string) => {
    if (!question.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ(""); setBusy(true);
    try {
      const res = await api.ask(question);
      setMsgs((m) => [...m, { role: "agent", res }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "error", text: e instanceof Error ? e.message : String(e) }]);
    } finally { setBusy(false); }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); send(q); };

  return (
    <Panel className="mx-auto h-[78vh] w-full max-w-4xl" title="Ask Perch"
      right={<span className="text-[11px] text-slate-500">{llmLive ? `${llmName ?? "LLM"} + index tools` : "Offline: cached answers + keyword search"}</span>}
      bodyClass="flex flex-col">
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {msgs.length === 0 && (
          <div className="py-6 text-center">
            <p className="text-lg text-slate-200">Ask follow-up questions about the mission.</p>
            <p className="mt-1 text-sm text-slate-500">The agent queries the frame index and entity memory with tools, and cites the frames it used.</p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              {SUGGESTED.map((s) => <Chip key={s} onClick={() => send(s)}>{s}</Chip>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <div key={i} className="flex justify-end"><p className="max-w-[80%] rounded-2xl rounded-br-sm bg-brand/15 px-4 py-2 text-sm text-teal-50">{m.text}</p></div>
        ) : m.role === "error" ? (
          <p key={i} className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">{m.text}</p>
        ) : (
          <div key={i} className="max-w-[92%]">
            <div className="rounded-2xl rounded-bl-sm border border-ink-700 bg-ink-850 px-4 py-3 text-sm leading-relaxed text-slate-200">
              <Rich text={m.res.answer} onFrame={onFrame} />
            </div>
            <p className="mt-1 pl-1 text-[11px] text-slate-500">
              {m.res.source === "llm" ? "AI agent" : "keyword router"}{m.res.cached ? " · cached" : ""}
              {m.res.trace.length > 0 && <> · tools: {m.res.trace.map((t) => t.tool).join(" → ")}</>}
            </p>
          </div>
        ))}
        {busy && <div className="flex items-center gap-2 text-sm text-slate-400"><Spinner /> Querying the index…</div>}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="flex gap-2 border-t border-ink-700 p-3">
        <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} placeholder="e.g. Did any vehicle visit more than once?"
          className="h-10 flex-1 rounded-lg border border-ink-600 bg-ink-850 px-3 text-sm text-slate-100 outline-none focus:border-brand/60" />
        <button disabled={busy || !q.trim()} className="h-10 rounded-lg bg-brand px-4 text-sm font-semibold text-ink-950 disabled:opacity-40">Ask</button>
      </form>
    </Panel>
  );
}

/** Renders markdown-lite (lists, **bold**) and turns [F123] citations into frame links. */
export function Rich({ text, onFrame }: { text: string; onFrame: (id: number) => void }) {
  const inline = (s: string, k: string): ReactNode[] =>
    s.split(/(\[F\d+\]|\*\*[^*]+\*\*)/g).map((part, i) => {
      const m = part.match(/^\[F(\d+)\]$/);
      if (m) return (
        <button key={k + i} onClick={() => onFrame(+m[1])}
          className="mx-0.5 rounded border border-brand/40 bg-brand/10 px-1 font-mono text-[11px] text-teal-200 hover:bg-brand/20">F{m[1]}</button>);
      if (part.startsWith("**")) return <strong key={k + i} className="text-slate-50">{part.slice(2, -2)}</strong>;
      return <span key={k + i}>{part}</span>;
    });
  return (
    <div className="space-y-1.5">
      {text.split("\n").filter(Boolean).map((line, i) => {
        const li = line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
        return li
          ? <div key={i} className="flex gap-2 pl-1"><span className="text-slate-500">•</span><span>{inline(li[1], `l${i}`)}</span></div>
          : <p key={i}>{inline(line.replace(/^#+\s*/, ""), `p${i}`)}</p>;
      })}
    </div>
  );
}
