import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type Network, type NetworkMap } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";

const WIDTH = 820;
const BOX = { width: 210, height: 44 };
const STEP = 60;
const COLUMNS = { outside: 10, network: 305, vm: 600 };

/** What a network is joined to besides the VMs; null when it is closed. */
function outsideOf(n: Network): "card" | "nat" | "host" | "other" | null {
  if (n.kind === "bridged") return "card";
  if (n.kind === "nat") return "nat";
  if (n.kind === "other") return "other";
  return n.host_ip ? "host" : null;
}

function Box({
  x,
  y,
  title,
  detail,
  className,
  onHover,
}: {
  x: number;
  y: number;
  title: string;
  detail: string;
  className: string;
  onHover?: (inside: boolean) => void;
}) {
  const short = (text: string, max: number) =>
    text.length > max ? `${text.slice(0, max - 1)}…` : text;
  return (
    <g
      className={`map-box ${className}`}
      transform={`translate(${x} ${y})`}
      onMouseEnter={() => onHover?.(true)}
      onMouseLeave={() => onHover?.(false)}
    >
      <title>{`${title}, ${detail}`}</title>
      <rect width={BOX.width} height={BOX.height} rx={3} />
      <text x={10} y={18}>
        {short(title, 27)}
      </text>
      <text x={10} y={34} className="map-detail">
        {short(detail, 34)}
      </text>
    </g>
  );
}

/** A picture of the virtual networks: the outside, the networks, the VMs. */
export function NetworkMapDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [map, setMap] = useState<NetworkMap | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  // The network or VM under the pointer: its links stand out.
  const [over, setOver] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .networkMap()
      .then((found) => !cancelled && setMap(found))
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err : new ApiError(0, "http.error", String(err)));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const networks = map?.networks ?? [];
  const vms = map?.vms ?? [];
  const row = (index: number) => 10 + index * STEP;
  const height = row(Math.max(networks.length, vms.length, 1));
  const middle = BOX.height / 2;
  const hover = (key: string) => (inside: boolean) => setOver(inside ? key : null);
  const faded = (...keys: string[]) => (over !== null && !keys.includes(over) ? " map-faded" : "");

  return (
    <Dialog
      open
      width={880}
      onOpenChange={(open) => !open && onClose()}
      title={t("networks.map.title")}
      buttons={
        <button type="button" className="button button-primary" onClick={onClose}>
          {t("common.close")}
        </button>
      }
    >
      {error && <ErrorMessage error={error} />}
      {map && (
        <div className="list map-frame">
          <svg
            viewBox={`0 0 ${WIDTH} ${height}`}
            width={WIDTH}
            height={height}
            role="img"
            aria-label={t("networks.map.title")}
          >
            {networks.map((n, i) =>
              outsideOf(n) ? (
                <line
                  key={n.name}
                  className={`map-link${n.active ? "" : " map-cut"}${faded(`n:${n.name}`)}`}
                  x1={COLUMNS.outside + BOX.width}
                  y1={row(i) + middle}
                  x2={COLUMNS.network}
                  y2={row(i) + middle}
                />
              ) : null,
            )}
            {vms.flatMap((vm, v) =>
              vm.plugs.map((plug) => {
                const n = networks.findIndex((x) => x.name === plug.network);
                const from = { x: COLUMNS.network + BOX.width, y: row(n) + middle };
                const to = { x: COLUMNS.vm, y: row(v) + middle };
                const half = (from.x + to.x) / 2;
                const cut = !plug.connected || !networks[n]?.active;
                return (
                  <path
                    key={`${vm.uuid}-${plug.mac}`}
                    className={`map-link${cut ? " map-cut" : ""}${faded(`n:${plug.network}`, `v:${vm.uuid}`)}`}
                    d={`M${from.x} ${from.y} C${half} ${from.y} ${half} ${to.y} ${to.x} ${to.y}`}
                  >
                    <title>{`${vm.name}, ${plug.network}, ${plug.mac}`}</title>
                  </path>
                );
              }),
            )}
            {networks.map((n, i) => {
              const outside = outsideOf(n);
              const kind =
                n.kind === "other"
                  ? t("networks.kind.other", { mode: n.forward_mode ?? "?" })
                  : t(`networks.kind.${n.kind}`);
              return (
                <g key={n.name}>
                  {outside && (
                    <Box
                      x={COLUMNS.outside}
                      y={row(i)}
                      className="map-outside"
                      title={
                        outside === "card"
                          ? (n.interface ?? "?")
                          : outside === "other"
                            ? (n.bridge ?? n.forward_mode ?? "?")
                            : t("networks.map.host")
                      }
                      detail={
                        outside === "host"
                          ? (n.host_ip ?? "?")
                          : outside === "nat"
                            ? `${n.host_ip ?? "?"}, ${t("networks.map.nat")}`
                            : t(`networks.map.${outside}`)
                      }
                    />
                  )}
                  <Box
                    x={COLUMNS.network}
                    y={row(i)}
                    className="map-network"
                    title={n.active ? n.name : `${n.name} (${t("networks.stopped")})`}
                    detail={[kind, n.subnet].filter(Boolean).join(", ")}
                    onHover={hover(`n:${n.name}`)}
                  />
                </g>
              );
            })}
            {vms.map((vm, i) => (
              <Box
                key={vm.uuid}
                x={COLUMNS.vm}
                y={row(i)}
                className={vm.state === "running" ? "map-vm map-on" : "map-vm"}
                title={vm.name}
                detail={t(`state.${vm.state}`)}
                onHover={hover(`v:${vm.uuid}`)}
              />
            ))}
          </svg>
        </div>
      )}
      <p className="muted">{t("networks.map.hint")}</p>
    </Dialog>
  );
}
