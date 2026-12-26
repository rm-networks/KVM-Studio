import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import "./Tutorial.css";
import { TUTORIALS, useTutorials, type Step, type TutorialId } from "./tutorials";

/** At the top of a window: what to do there, one step at a time, by doing it. */
export function Tutorial({ id }: { id: TutorialId }) {
  const { t } = useTranslation();
  const { wanted, shown } = useTutorials();
  const [step, setStep] = useState(() => (wanted(id) ? 0 : -1));
  // Asked again from the Help menu while its tab is open.
  const asked = wanted(id);
  const [was, setWas] = useState(asked);
  if (asked !== was) {
    setWas(asked);
    if (asked) setStep(0);
  }
  const bar = useRef<HTMLElement>(null);
  const steps: readonly Step[] = TUTORIALS[id];
  const current = steps[step];

  const started = current !== undefined;
  useEffect(() => {
    if (started) shown(id);
  }, [started, shown, id]);

  useEffect(() => {
    const dialog = bar.current?.closest(".dialog, .lab-tab");
    if (!current || !dialog) return;
    const next = () => setStep((now) => now + 1);
    const count = () => (current.grows ? dialog.querySelectorAll(current.grows).length : 0);
    let before = count();
    // What the window loads by itself is not the step being done.
    let acted = false;
    const act = () => (acted = true);
    dialog.addEventListener("pointerdown", act);
    dialog.addEventListener("keydown", act);
    let target: Element | null = null;
    // The window fills in after it opens, and changes while it is used.
    const look = () => {
      const found = dialog.querySelector(current.target);
      if (found !== target) {
        target?.removeAttribute("data-shown");
        if (current.on) target?.removeEventListener(current.on, next);
        target = found;
        target?.setAttribute("data-shown", "");
        if (current.on) target?.addEventListener(current.on, next);
      }
      const now = count();
      if (acted && now > before) next();
      else before = now;
    };
    look();
    const watch = new MutationObserver(look);
    watch.observe(dialog, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["class"],
    });
    return () => {
      watch.disconnect();
      dialog.removeEventListener("pointerdown", act);
      dialog.removeEventListener("keydown", act);
      target?.removeAttribute("data-shown");
      if (current.on) target?.removeEventListener(current.on, next);
    };
  }, [current]);

  if (!current) return null;
  const last = step === steps.length - 1;
  return (
    <section ref={bar} className="tutorial" aria-label={t("tutorials.title")}>
      <p aria-live="polite">
        <span className="tutorial-count">
          {t("tutorials.step", { step: step + 1, count: steps.length })}
        </span>{" "}
        {t(`tutorials.${id}.${current.name}`)}
      </p>
      {!last && (
        <button type="button" className="button" onClick={() => setStep(-1)}>
          {t("tutorials.skip")}
        </button>
      )}
      <button type="button" className="button" onClick={() => setStep(last ? -1 : step + 1)}>
        {t(last ? "tutorials.done" : "tutorials.next")}
      </button>
    </section>
  );
}
