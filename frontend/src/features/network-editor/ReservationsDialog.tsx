import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type Network, type NetworkMap, type Reservation } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";

const toApiError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

/** The addresses the DHCP server of a network always gives to the same cards. */
export function ReservationsDialog({
  network,
  onClose,
}: {
  network: Network;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [rows, setRows] = useState<Reservation[] | null>(null);
  const [vms, setVms] = useState<NetworkMap["vms"]>([]);
  const [mac, setMac] = useState("");
  const [ip, setIp] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .reservations(network.name)
      .then((r) => !cancelled && setRows(r.reservations))
      .catch((err: unknown) => !cancelled && setError(toApiError(err)));
    // Only to propose the cards: the addresses can be written without it.
    api
      .networkMap()
      .then((map) => !cancelled && setVms(map.vms))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [network.name]);

  const cards = vms.flatMap((vm) =>
    vm.plugs
      .filter((plug) => plug.network === network.name)
      .map((plug) => ({ mac: plug.mac.toLowerCase(), vm: vm.name })),
  );
  const free = cards.filter((c) => !rows?.some((r) => r.mac === c.mac));
  const owner = (address: string) => cards.find((c) => c.mac === address)?.vm;

  const save = (wanted: Reservation[], done?: () => void) => {
    setBusy(true);
    setError(null);
    api
      .setReservations(network.name, wanted)
      .then(() => api.reservations(network.name))
      .then((r) => {
        setRows(r.reservations);
        done?.();
      })
      .catch((err: unknown) => setError(toApiError(err)))
      .finally(() => setBusy(false));
  };

  return (
    <Dialog
      open
      width={620}
      onOpenChange={(open) => !open && onClose()}
      title={t("networks.reservations.title", { name: network.name })}
      buttons={
        <button type="button" className="button button-primary" onClick={onClose}>
          {t("common.close")}
        </button>
      }
    >
      <p className="muted">{t("networks.reservations.hint")}</p>
      {error && <ErrorMessage error={error} />}
      <div className="list net-forwards">
        <table className="table">
          <thead>
            <tr>
              <th>{t("networks.reservations.vm")}</th>
              <th>{t("networks.reservations.mac")}</th>
              <th>{t("networks.reservations.ip")}</th>
              <th>{t("networks.reservations.name")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {(rows ?? []).map((r) => (
              <tr key={r.mac}>
                <td>{owner(r.mac) ?? "-"}</td>
                <td className="mono">{r.mac}</td>
                <td className="mono">{r.ip}</td>
                <td>{r.name || "-"}</td>
                <td>
                  <button
                    type="button"
                    className="button"
                    disabled={busy}
                    aria-label={t("networks.reservations.removeOf", { ip: r.ip })}
                    onClick={() => save((rows ?? []).filter((x) => x.mac !== r.mac))}
                  >
                    {t("networks.forwardRemove")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const added = { mac: mac.trim().toLowerCase(), ip: ip.trim(), name: name.trim() };
          save([...(rows ?? []), added], () => {
            setMac("");
            setIp("");
            setName("");
          });
        }}
      >
        <fieldset className="group">
          <legend>{t("networks.reservations.add")}</legend>
          <div className="net-form">
            {free.length > 0 && (
              <label>
                {t("networks.reservations.card")}
                <select
                  value={free.some((c) => c.mac === mac) ? mac : ""}
                  onChange={(e) => setMac(e.target.value)}
                >
                  <option value="">{t("networks.reservations.other")}</option>
                  {free.map((c) => (
                    <option key={c.mac} value={c.mac}>
                      {c.vm} ({c.mac})
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              {t("networks.reservations.mac")}
              <input type="text" value={mac} onChange={(e) => setMac(e.target.value)} />
            </label>
            <label>
              {t("networks.reservations.ip")}
              <input type="text" value={ip} onChange={(e) => setIp(e.target.value)} />
            </label>
            <label>
              {t("networks.reservations.name")}
              <input
                type="text"
                value={name}
                placeholder={t("networks.reservations.optional")}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          </div>
          <div className="net-row-buttons">
            <button
              type="submit"
              className="button"
              disabled={busy || rows === null || !mac.trim() || !ip.trim()}
            >
              {t("networks.reservations.confirm")}
            </button>
          </div>
        </fieldset>
      </form>
    </Dialog>
  );
}
