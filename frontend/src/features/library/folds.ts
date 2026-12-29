import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "../../api/client";

/** What is folded up in the library, remembered from one start to the next. */
export interface Folds {
  isClosed: (node: string) => boolean;
  toggle: (node: string) => void;
}

export function useFolds(enabled: boolean): Folds {
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    if (!enabled) return;
    api.closedNodes().then(
      (nodes) => setClosed(new Set(nodes)),
      () => undefined,
    );
  }, [enabled]);
  const toggle = useCallback(
    (node: string) => {
      const next = new Set(closed);
      if (!next.delete(node)) next.add(node);
      setClosed(next);
      api.closeNodes([...next]).catch(() => undefined);
    },
    [closed],
  );
  return useMemo(() => ({ isClosed: (node) => closed.has(node), toggle }), [closed, toggle]);
}
