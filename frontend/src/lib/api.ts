export const API = process.env.NEXT_PUBLIC_API_BASE ?? "";

export type Severity = "info" | "low" | "medium" | "high" | "critical";

export interface Zone { id: string; name: string; kind: string; x: number; y: number; w: number; h: number }

export interface Frame {
  id: number; ts: string; description: string; zone: string | null; zone_name: string;
  lat: number | null; lon: number | null; x: number | null; y: number | null; alt_m: number | null;
  heading_deg: number | null; battery_pct: number | null; mode: string | null; objects: string;
  image: string | null; source: string;
}

export interface Detection {
  frame_id: number; ts: string; entity_id: string; cls: string; type: string | null; color: string | null;
  make: string | null; model: string | null; plate: string | null; attire: string | null; action: string;
  zone: string | null; cues: string; summary: string; label?: string;
}

export interface Alert {
  id: number; ts: string; frame_id: number; entity_id: string | null; rule_id: string; rule_name: string;
  category: string; severity: Severity; zone: string | null; message: string; status: "raised" | "suppressed";
  suppress_reason: string | null; headline: string; reasoning: string | null; recommendations: string[];
  evidence: string[]; triage_source: string | null;
}

export interface EventRow { ts: string; frame_id: number; entity_id: string; type: string; zone: string; summary: string }

export interface FrameResult { frame: Frame; detections: Detection[]; events: EventRow[]; alerts: Alert[] }

export interface Entity {
  id: string; cls: string; label: string; attrs: Record<string, string>; known_label: string | null;
  first_seen: string; last_seen: string; sightings: number;
  visits: { start: string; end: string; entered: boolean }[]; zones: string[];
  detections?: Detection[]; alerts?: Alert[];
}

export interface Evaluation {
  perception: { precision: number; recall: number; true_positives: number; false_positives: number; false_negatives: number };
  identity: { objects: number; accuracy: number; split_identities: Record<string, string[]>; merged_identities: Record<string, string[]> };
  alerts: { precision: number; recall: number; raised: number; expected: number; suppressed: number;
    missed: { rule: string; start: string; end: string }[]; false_alarms: { ts: string; rule: string }[] };
}

export interface Mission {
  site: { name: string; size: { w: number; h: number }; zones: Zone[]; known: { id: string; label: string; schedule: string }[];
    business_hours: string };
  start: string; end: string;
  stats: { frames: number; detections: number; entities: number; alerts_raised: number; alerts_suppressed: number;
    by_class: Record<string, number> };
  summary: { summary: string; source: string };
  evaluation: Evaluation;
  llm_live: boolean;
  llm_name?: string;
}

export interface FrameRow extends Frame {
  detections: { entity_id: string; cls: string; type: string | null; action: string; summary: string }[];
  has_alert: boolean;
}

export interface TimelineItem {
  ts: string; frame_id: number; entity_id: string | null; kind: "sighting" | "alert"; text: string; severity?: Severity;
}

export interface Incident {
  id: string; kind: string; severity: Severity; start: string; end: string; title: string;
  entities: { id: string; label: string; allowlist: string | null }[];
  zones: { id: string; name: string }[]; alert_ids: number[]; alerts: Alert[]; frames: number[];
  timeline: TimelineItem[]; history: { entity_id: string; text: string; frame_id: number | null }[];
  evidence: string[]; related: { incident_id: string; kind: "same_entity" | "possible"; text: string }[];
  report: { title: string; summary: string; assessment: string; recommended_actions: string[]; open_questions: string[] };
  report_source: "llm" | "template";
}

export interface RuleDef {
  id: string; name: string; category: string; severity: Severity; when: Record<string, unknown>;
  scope: string; cooldown_min: number; message: string; readback?: string[];
}

export interface RuleTest {
  count: number; entities: string[];
  hits: { ts: string; frame_id: number; entity_id: string | null; severity: Severity; message: string; description: string }[];
}

export interface RuleDraft {
  ok: boolean; errors?: string[]; draft?: Record<string, unknown>;
  explanation?: string; assumptions?: string[]; unsupported?: string[];
  rule?: RuleDef; readback?: string[]; yaml?: string; test?: RuleTest;
}

export interface RobustScore {
  perception_precision: number; perception_recall: number; identity_accuracy: number;
  alert_precision: number; alert_recall: number; raised: number; expected: number;
}
export interface RobustSet { id: string; label: string; author: string; role: string; after: RobustScore; before: RobustScore | null }

export interface RuleList { builtin: RuleDef[]; custom: RuleDef[] }

export interface Waypoint { x: number; y: number; alt: number | null; kind: "start" | "transit" | "orbit" | "hold" | "follow" | "return"; ts: string }
export interface PlanStep { ts: string | null; text: string; needs_approval?: boolean }
export interface ResponsePlan {
  id: string; incident_id: string; severity: Severity; mode: "hazard" | "vehicle" | "person"; title: string;
  trigger: { alert_id: number; frame_id: number; ts: string; rule_name: string; zone: string };
  start: { x: number; y: number; battery: number; where: string; source: "patrol" | "dock" };
  dock: { x: number; y: number }; waypoints: Waypoint[]; steps: PlanStep[];
  updates: { ts: string; alert_id: number | null; zone: string; text: string }[];
  distance_m: number; transit_s: number; hold_max_min: number;
  battery: { now: number; reserve: number; after_flight_only: number };
  why: string[]; limits: string[]; simulated: boolean;
  coverage: { from: string; to: string; minutes: number; frames: number; patrol_frames_with_target: number;
    patrol_looking_elsewhere: number; elsewhere_zones: string[] } | null;
}

export interface AskResult { answer: string; frames: number[]; trace: { tool: string; input?: unknown }[]; source: string; cached?: boolean }

async function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  const r = await fetch(API + path, {
    method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `Error ${r.status}`);
  return r.json();
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(API + path);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export const api = {
  mission: () => get<Mission>("/api/mission"),
  replay: () => get<FrameResult[]>("/api/replay"),
  frames: (p: Record<string, string>) =>
    get<FrameRow[]>("/api/frames?" + new URLSearchParams(Object.entries(p).filter(([, v]) => v))),
  frame: (id: number) => get<Frame & { detections: Detection[]; alerts: Alert[] }>(`/api/frames/${id}`),
  entities: () => get<Entity[]>("/api/entities"),
  incidents: () => get<Incident[]>("/api/incidents"),
  responses: () => get<ResponsePlan[]>("/api/responses"),
  rules: () => get<RuleList>("/api/rules"),
  robustness: () => get<RobustSet[]>("/api/robustness"),
  draftRule: (text: string) => send<RuleDraft>("/api/rules/draft", "POST", { text }),
  activateRule: (rule: RuleDef) => send<RuleList>("/api/rules/activate", "POST", { rule }),
  deleteRule: (id: string) => send<RuleList>(`/api/rules/${id}`, "DELETE"),
  entity: (id: string) => get<Entity>(`/api/entities/${id}`),
  ask: async (question: string): Promise<AskResult> => {
    const r = await fetch(API + "/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `Error ${r.status}`);
    return r.json();
  },
};

export const hhmm = (ts: string) => ts.slice(11, 16);
export const day = (ts: string) =>
  new Date(ts).toLocaleDateString("en-GB", { day: "2-digit", month: "short" });

export const SEV: Record<Severity, { text: string; bg: string; ring: string; dot: string; label: string }> = {
  critical: { text: "text-rose-300", bg: "bg-rose-500/15", ring: "ring-rose-500/40", dot: "bg-rose-500", label: "Critical" },
  high: { text: "text-orange-300", bg: "bg-orange-500/15", ring: "ring-orange-500/40", dot: "bg-orange-500", label: "High" },
  medium: { text: "text-amber-200", bg: "bg-amber-400/15", ring: "ring-amber-400/40", dot: "bg-amber-400", label: "Medium" },
  low: { text: "text-sky-300", bg: "bg-sky-500/15", ring: "ring-sky-500/40", dot: "bg-sky-400", label: "Low" },
  info: { text: "text-slate-300", bg: "bg-slate-500/15", ring: "ring-slate-500/40", dot: "bg-slate-400", label: "Info" },
};

export const CLS_COLOR: Record<string, string> = {
  vehicle: "#38bdf8", person: "#f472b6", animal: "#a3e635", hazard: "#fb7185",
};
