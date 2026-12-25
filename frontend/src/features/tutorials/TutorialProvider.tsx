import { useCallback, useEffect, useMemo, useRef, type ReactNode } from "react";

import { api, type Tutorials } from "../../api/client";
import { TutorialContext, type TutorialId } from "./tutorials";

interface Props {
  /** Chosen in Help > Tutorials: plays even when seen or turned off. */
  asked: TutorialId | null;
  onShown: () => void;
  /** Read again when it changes; false for a guest. */
  offered: boolean;
  children: ReactNode;
}

export function TutorialProvider({ asked, onShown, offered, children }: Props) {
  // Read by the windows when they open: nothing is drawn again for it.
  const known = useRef<Tutorials>({ offered: false, seen: [] });

  useEffect(() => {
    if (!offered) {
      known.current = { ...known.current, offered: false };
      return;
    }
    api.tutorials().then(
      (answer) => (known.current = answer),
      () => undefined, // no tutorial, and nothing else is lost
    );
  }, [offered]);

  const wanted = useCallback(
    (id: TutorialId) => asked === id || (known.current.offered && !known.current.seen.includes(id)),
    [asked],
  );
  const shown = useCallback(
    (id: TutorialId) => {
      onShown();
      if (known.current.seen.includes(id)) return;
      known.current = { ...known.current, seen: [...known.current.seen, id] };
      api.tutorialSeen(id).catch(() => undefined);
    },
    [onShown],
  );
  const state = useMemo(() => ({ wanted, shown }), [wanted, shown]);
  return <TutorialContext.Provider value={state}>{children}</TutorialContext.Provider>;
}
