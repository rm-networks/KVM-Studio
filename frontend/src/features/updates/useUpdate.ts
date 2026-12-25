import { useCallback, useEffect, useState } from "react";

import { api, type UpdateState } from "../../api/client";

const LOOK_MS = 30 * 60 * 1000;

/** What is known of a newer version. The server asks the project, once a day at most. */
export function useUpdate(enabled: boolean) {
  const [update, setUpdate] = useState<UpdateState | null>(null);
  const look = useCallback(() => {
    api.updateState().then(setUpdate, () => undefined);
  }, []);
  useEffect(() => {
    if (!enabled) return;
    // The first question of the day is asked a minute after the start.
    const first = setTimeout(look, 90_000);
    const timer = setInterval(look, LOOK_MS);
    look();
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [enabled, look]);
  return { update, setUpdate };
}
