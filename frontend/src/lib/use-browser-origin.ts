"use client";

import { useSyncExternalStore } from "react";

export function useBrowserOrigin(): string {
  return useSyncExternalStore(
    () => () => undefined,
    () => window.location.origin,
    () => "",
  );
}
