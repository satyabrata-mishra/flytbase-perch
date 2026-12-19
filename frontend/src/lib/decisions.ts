"use client";
import { useSyncExternalStore } from "react";

/** Operator decisions on response flights. Kept in this browser only: no drone is connected, and one
 *  visitor's approval must not change what the next visitor sees. */
export type Decision = "approved" | "rejected";
let state: Record<string, Decision> = {};
const subs = new Set<() => void>();

export function decide(planId: string, d: Decision | null) {
  const next = { ...state };
  if (d) next[planId] = d; else delete next[planId];
  state = next;
  subs.forEach((f) => f());
}

export function useDecisions(): Record<string, Decision> {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => state, () => state);
}
