import { useEffect, useState } from "react";
import { api, ApiError, type Stats } from "../api/client";

const POLL_MS = 1000;

/**
 * charbench figures for a run (or one PDB): the whole series once, then only newer seconds every POLL_MS
 * while the server says the run is live. When `live` turns false the series is fetched whole again, so the
 * final picture comes from the complete logs.
 */
export function useStats(path: string | null, live: boolean) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    let timer: number | undefined;
    let acc: Stats | null = null;
    let last: number | undefined;
    const tick = async () => {
      try {
        const r = await api.stats(path, last);
        if (cancelled) return;
        acc = acc && last !== undefined
          ? {
              ...r, points: acc.points.concat(r.points),
              by_pdb: r.by_pdb && { names: r.by_pdb.names, points: (acc.by_pdb?.points ?? []).concat(r.by_pdb.points) },
            }
          : r;
        if (acc.points.length) last = acc.points[acc.points.length - 1][0];
        setStats(acc);
        setError(null);
        if (r.live) timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof ApiError ? e.message : (e as Error).message);
        if (live && !(e instanceof ApiError && e.status === 404)) timer = window.setTimeout(tick, POLL_MS * 3);
      }
    };
    void tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [path, live]);

  return { stats, error };
}
