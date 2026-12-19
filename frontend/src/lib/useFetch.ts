"use client";
import { useEffect, useRef, useState } from "react";

/** Fetch keyed by `key`: loading/error state is derived from whether the stored result matches the key. */
export function useFetch<T>(key: string | null, fn: () => Promise<T>) {
  const [state, setState] = useState<{ key: string | null; data?: T; error?: string }>({ key: null });
  const fnRef = useRef(fn);
  useEffect(() => { fnRef.current = fn; });
  useEffect(() => {
    if (key == null) return;
    let live = true;
    fnRef.current()
      .then((data) => live && setState({ key, data }))
      .catch((e) => live && setState({ key, error: e instanceof Error ? e.message : String(e) }));
    return () => { live = false; };
  }, [key]);
  const fresh = state.key === key;
  return { data: fresh ? state.data : undefined, error: fresh ? state.error : undefined, loading: key != null && !fresh };
}
