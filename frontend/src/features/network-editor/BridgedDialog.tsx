import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type HostCard } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useDriver } from "../../components/useDriver";
import { DRIVERS, driverFor } from "../../platform/drivers";

interface Props {
  name: string;
  /** The card it joins today; null for a network to make. */
  card: string | null;
  onDone: () => void;
  onClose: () => void;
}

/** Chooses the card of this computer the bridged network joins. */
export function BridgedDialog({ name, card, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const [cards, setCards] = useState<HostCard[] | null>(null);
  const [chosen, setChosen] = useState(card);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const installDriver = useDriver();
  const [installing, setInstalling] = useState(false);

  const load = useCallback(() => {
    api.hostCards().then(
      (found) => {
        setError(null);
        setCards(found);
        setChosen((now) => now ?? found.find((c) => !c.wireless)?.name ?? null);
      },
      (err: unknown) => {
        setCards([]);
        if (err instanceof ApiError) setError(err);
      },
    );
  }, []);
  useEffect(load, [load]);

  const save = () => {
    if (chosen === null) return;
    setBusy(true);
    api.setBridged(name, chosen).then(onDone, (err: unknown) => {
      setBusy(false);
      if (err instanceof ApiError) setError(err);
    });
  };
  const driver = error && driverFor(error.code);
  const onDriver = driver
    ? {
        name: DRIVERS[driver],
        busy: installing,
        install: () => {
          setInstalling(true);
          installDriver(driver, load, () => setInstalling(false));
        },
      }
    : undefined;
  const wifiOnly = cards !== null && cards.length > 0 && cards.every((c) => c.wireless);
  const details = (c: HostCard) =>
    c.wireless
      ? t("networks.bridged.wireless")
      : !c.connected
        ? t("networks.bridged.unplugged")
        : c.default
          ? t("networks.bridged.usual")
          : "";

  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && onClose()}
      title={t("networks.bridged.title", { name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || chosen === null || chosen === card}
            onClick={save}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t("networks.bridged.intro")}</p>
      <fieldset className="group">
        <legend>{t("networks.bridged.card")}</legend>
        {cards?.map((c) => (
          <label key={c.name} className="check">
            <input
              type="radio"
              checked={chosen === c.name}
              disabled={c.wireless}
              onChange={() => setChosen(c.name)}
            />
            {c.description || c.name} <span className="muted">{details(c)}</span>
          </label>
        ))}
        {cards?.length === 0 && !driver && <p className="muted">{t("networks.bridged.none")}</p>}
      </fieldset>
      <p className="muted">
        {t(wifiOnly ? "networks.bridged.wifiOnly" : "networks.bridged.hostHint")}
      </p>
      {error && <ErrorMessage error={error} onDriver={onDriver} />}
    </Dialog>
  );
}
