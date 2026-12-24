import { useEffect, useState } from "react";

import type { ApiError } from "../../api/client";
import { asError } from "./useNode";

const REFRESH_MS = 3000;

/** How busy a host is, read again and again while its page shows, never otherwise. */
export function useUsage<T>(
  read: () => Promise<T>,
  active: boolean,
): { usage: T | null; error: ApiError | null } {
  const [usage, setUsage] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    if (!active) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const next = async () => {
      if (document.visibilityState !== "hidden") {
        try {
          const found = await read();
          if (gone) return;
          setUsage(found);
          setError(null);
        } catch (err) {
          if (gone) return;
          setError(asError(err));
        }
      }
      timer = setTimeout(() => void next(), REFRESH_MS);
    };
    void next();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [read, active]);
  return { usage, error };
}
