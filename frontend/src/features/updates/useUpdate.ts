import { useCallback, useEffect, useState } from "react";

import { api, type UpdateState } from "../../api/client";

const LOOK_MS = 30 * 60 * 1000;

// The server asks the project as it starts: its answer, then another try a minute later.
const FIRST_LOOKS_MS = [0, 10_000, 90_000];

/** What is known of a newer version. Only the server asks the project. */
export function useUpdate(enabled: boolean) {
  const [update, setUpdate] = useState<UpdateState | null>(null);
  const look = useCallback(() => {
    api.updateState().then(setUpdate, () => undefined);
  }, []);
  useEffect(() => {
    if (!enabled) return;
    const first = FIRST_LOOKS_MS.map((after) => setTimeout(look, after));
    const timer = setInterval(look, LOOK_MS);
    return () => {
      first.forEach(clearTimeout);
      clearInterval(timer);
    };
  }, [enabled, look]);
  return { update, setUpdate };
}
