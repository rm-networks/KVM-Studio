import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type LabMap, type LabMapNic, type LabMapVm, type Network } from "../../api/client";
import { NetworkOptions } from "../../components/NetworkOptions";
import { formatMemory } from "../../i18n/units";
import { features } from "../../platform/features";
import { connect } from "./connect";
import { parseVlans } from "./geometry";
import type { Selection } from "./selection";

interface Props {
  map: LabMap;
  selected: Selection | null;
  busy: boolean;
  /** Runs a change, says what failed, and reads the lab again. */
  run: (title: string, work: () => Promise<unknown>) => Promise<void>;
  onEditNetwork: (name: string) => void;
  onReservations: (network: Network) => void;
  onDeleteNetwork: (network: Network) => void;
  onRemoveNic: (vm: LabMapVm, nic: LabMapNic) => void;
  onOpenVm: (uuid: string, name: string) => void;
}

/** What can be done with the box or the cable that is chosen. */
export function SidePanel(props: Props) {
  const { map, selected } = props;
  const { t } = useTranslation();
  if (selected?.kind === "network") {
    const network = map.networks.find((n) => n.name === selected.name);
    if (network) return <NetworkPart {...props} network={network} />;
  }
  const vm = map.vms.find((v) => selected && "uuid" in selected && v.uuid === selected.uuid);
  if (vm && selected?.kind === "vm") return <VmPart key={vm.uuid} {...props} vm={vm} />;
  const nic = vm?.nics.find((n) => selected?.kind === "nic" && n.mac === selected.mac);
  if (vm && nic) {
    const now = `${nic.mac} ${nic.network} ${nic.vlans.join()} ${nic.reserved} ${nic.connected}`;
    return <NicPart key={now} {...props} vm={vm} nic={nic} />;
  }
  return (
    <div className="lab-side">
      <p className="muted">{t("labs.hint")}</p>
    </div>
  );
}

function NetworkPart({
  map,
  network,
  busy,
  run,
  onEditNetwork,
  onReservations,
  onDeleteNetwork,
}: Props & { network: Network }) {
  const { t } = useTranslation();
  const users = map.vms.filter((vm) => vm.nics.some((nic) => nic.network === network.name));
  const rows: [string, string][] = [
    [t("networks.col.subnet"), network.subnet ?? "-"],
    [t("networks.hostIp"), network.host_ip ?? "-"],
    [t("networks.col.dhcp"), network.dhcp ? `${network.dhcp.start} - ${network.dhcp.end}` : "-"],
  ];
  if (features().vlans && network.kind !== "bridged") {
    rows.push([t("labs.vlans"), network.vlans ? t("networks.enabled") : "-"]);
  }
  const free = users.length === 0;
  return (
    <div className="lab-side">
      <h3>{network.name}</h3>
      <dl>
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <div className="lab-side-buttons">
        <button type="button" className="button" onClick={() => onEditNetwork(network.name)}>
          {t("labs.editNetwork")}
        </button>
        {features().dhcp_reservations && network.dhcp && (
          <button type="button" className="button" onClick={() => onReservations(network)}>
            {t("networks.reservations.open")}
          </button>
        )}
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() =>
            void run(network.name, () =>
              api.setNetworkState(network.name, { active: !network.active }),
            )
          }
        >
          {t(network.active ? "labs.stopNetwork" : "labs.startNetwork")}
        </button>
        <button
          type="button"
          className="button"
          disabled={busy || !free}
          title={free ? undefined : t("labs.stillJoined")}
          onClick={() => onDeleteNetwork(network)}
        >
          {t("networks.remove")}
        </button>
      </div>
    </div>
  );
}

function VmPart({ map, vm, busy, run, onOpenVm }: Props & { vm: LabMapVm }) {
  const { t } = useTranslation();
  const [network, setNetwork] = useState(map.networks[0]?.name ?? "");
  const off = vm.state === "shutoff" || vm.state === "suspended";
  return (
    <div className="lab-side">
      <h3>{vm.name}</h3>
      <p>
        {t(`state.${vm.state}`)},{" "}
        {t("labs.resources", { memory: formatMemory(vm.memory_mib), vcpus: vm.vcpus })}
      </p>
      <div className="lab-side-buttons">
        <button type="button" className="button" onClick={() => onOpenVm(vm.uuid, vm.name)}>
          {t("labs.openVm")}
        </button>
        <button
          type="button"
          className="button"
          disabled={busy || !(off || vm.state === "running")}
          onClick={() => void run(vm.name, () => api.power(vm.uuid, off ? "start" : "shutdown"))}
        >
          {t(off ? "power.start" : "power.shutdown")}
        </button>
      </div>
      <label className="lab-field">
        {t("labs.connectTo")}
        <select value={network} onChange={(e) => setNetwork(e.target.value)}>
          <NetworkOptions networks={map.networks} />
        </select>
      </label>
      <div className="lab-side-buttons">
        <button
          type="button"
          className="button"
          disabled={busy || !network}
          onClick={() => void run(vm.name, () => connect(vm, network))}
        >
          {t("labs.addCard")}
        </button>
      </div>
    </div>
  );
}

function NicPart({
  map,
  vm,
  nic,
  busy,
  run,
  onEditNetwork,
  onRemoveNic,
}: Props & { vm: LabMapVm; nic: LabMapNic }) {
  const { t } = useTranslation();
  const [joined, setJoined] = useState(nic.network ?? "");
  const [vlans, setVlans] = useState(nic.vlans.join(", "));
  const [connected, setConnected] = useState(nic.connected);
  const [address, setAddress] = useState(nic.reserved);
  const network = map.networks.find((n) => n.name === joined);
  const tags = network?.vlans ? parseVlans(vlans) : [];
  const keeps = features().dhcp_reservations && !!network?.dhcp;

  const apply = () =>
    run(vm.name, async () => {
      const before = map.reservations[nic.network ?? ""] ?? [];
      const mac = nic.mac.toLowerCase();
      if (joined !== nic.network && nic.reserved && nic.network) {
        await api.setReservations(
          nic.network,
          before.filter((r) => r.mac !== mac),
        );
      }
      await api.changeNic(vm.uuid, nic.mac, {
        ...(joined !== nic.network ? { network: joined } : {}),
        ...(connected !== nic.connected ? { connected } : {}),
        ...(features().vlans && tags ? { vlans: tags } : {}),
      });
      const wanted = keeps ? address.trim() : "";
      const kept = map.reservations[joined] ?? [];
      if (keeps && wanted !== (kept.find((r) => r.mac === mac)?.ip ?? "")) {
        const others = kept.filter((r) => r.mac !== mac);
        const name = vm.name
          .replace(/[^A-Za-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 63);
        await api.setReservations(joined, wanted ? [...others, { mac, ip: wanted, name }] : others);
      }
    });

  return (
    <div className="lab-side">
      <h3>{t("labs.cardOf", { name: vm.name })}</h3>
      <p className="mono">{nic.mac}</p>
      <label className="lab-field">
        {t("networks.col.name")}
        <select value={joined} onChange={(e) => setJoined(e.target.value)}>
          <NetworkOptions networks={map.networks} />
        </select>
      </label>
      {features().vlans && network && network.kind !== "bridged" && network.kind !== "other" && (
        <>
          <label className="lab-field">
            {t("labs.vlans")}
            <input
              type="text"
              value={network.vlans ? vlans : ""}
              disabled={!network.vlans}
              placeholder={t("labs.noVlan")}
              onChange={(e) => setVlans(e.target.value)}
            />
          </label>
          {network.vlans ? (
            <p className={tags === null ? "field-error" : "muted"}>
              {t(tags === null ? "errors.net.bad_vlan" : "labs.vlansHint")}
            </p>
          ) : (
            <p className="muted">
              {t("labs.vlansOff")}{" "}
              <button
                type="button"
                className="link-button"
                onClick={() => onEditNetwork(network.name)}
              >
                {t("labs.editNetwork")}
              </button>
            </p>
          )}
        </>
      )}
      {keeps && (
        <label className="lab-field">
          {t("labs.reserved")}
          <input
            type="text"
            value={address}
            placeholder={nic.address || t("labs.anyAddress")}
            onChange={(e) => setAddress(e.target.value)}
          />
        </label>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={connected}
          onChange={(e) => setConnected(e.target.checked)}
        />
        {t("labs.plugged")}
      </label>
      <div className="lab-side-buttons">
        <button
          type="button"
          className="button button-primary"
          disabled={busy || tags === null}
          onClick={() => void apply()}
        >
          {t("common.apply")}
        </button>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => onRemoveNic(vm, nic)}
        >
          {t("labs.removeCard")}
        </button>
      </div>
    </div>
  );
}
