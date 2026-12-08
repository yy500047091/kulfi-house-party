"use client";

import { useEffect, useState } from "react";

export function useNow(enabled: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    const timer = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(timer);
  }, [enabled]);
  return now;
}

export function remainingFromServer(deadline: string | null | undefined, serverNow: string | undefined, receivedAt: number | undefined, localNow: number): number {
  if (!deadline) return 0;
  const end = Date.parse(deadline);
  if (!Number.isFinite(end)) return 0;
  const serverReference = serverNow ? Date.parse(serverNow) : localNow;
  const arrival = receivedAt ?? localNow;
  if (!Number.isFinite(serverReference)) return 0;
  return Math.max(0, end - (serverReference + Math.max(0, localNow - arrival)));
}
