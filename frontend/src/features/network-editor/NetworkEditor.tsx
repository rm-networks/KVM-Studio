import { Info } from "lucide-react";
import { type ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  ApiError,
  type Network,
  type NetworkImport,
  type NetworkSettings,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { PromptDialog } from "../../components/PromptDialog";
import { saveTextFile } from "../../platform/files";
import { features } from "../../platform/features";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { BridgedDialog } from "./BridgedDialog";
import { DhcpSettingsDialog } from "./DhcpSettingsDialog";
import { NatSettingsDialog } from "./NatSettingsDialog";
import { DiagnosisDialog } from "./DiagnosisDialog";
import { ReservationsDialog } from "./ReservationsDialog";
import { type Draft, draftFrom, firstHost, fittedRange, sameDraft, settingsFrom } from "./draft";
import { defaultDhcp, joinCidr } from "./subnet";
import "./NetworkEditor.css";

/** Its usual name: number 0 is kept for it. */
const BRIDGED_NAME = "kvmnet0";
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/;

type Pending =
  | { kind: "delete"; network: Network; users: string[] }
  | { kind: "check" }
  | { kind: "reservations"; network: Network }
  | { kind: "rename"; network: Network }
  | { kind: "defaults" }
  | { kind: "dhcp"; network: Network }
  | { kind: "nat"; network: Network }
  | { kind: "bridged"; name: string; card: string | null }
  // The network must restart while VMs use it: they are stopped, then started again.
  | { kind: "stop"; name: string; settings: NetworkSettings; running: string[]; force: boolean }
  | null;

export function NetworkEditor({
  initial = null,
  onClose,
}: {
  /** The network shown first. */
  initial?: string | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [networks, setNetworks] = useState<Network[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [selected, setSelected] = useState<string | null>(initial);
  const [pending, setPending] = useState<Pending>(null);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const receive = useCallback((list: Network[]) => {
    setNetworks(list);
    setDrafts({});
    setSelected((current) =>
      current && list.some((n) => n.name === current) ? current : (list[0]?.name ?? null),
    );
  }, []);

  const fail = useCallback(
    (err: unknown) => {
      notifyError(t("networks.title"), err);
      setNetworks([]);
    },
    [notifyError, t],
  );

  const load = useCallback(() => api.networks().then(receive).catch(fail), [receive, fail]);

  useEffect(() => {
    let cancelled = false;
    api
      .networks()
      .then((list) => !cancelled && receive(list))
      .catch((err: unknown) => !cancelled && fail(err));
    return () => {
      cancelled = true;
    };
  }, [receive, fail]);

  const network = networks?.find((n) => n.name === selected) ?? null;
  const original = network ? draftFrom(network) : null;
  const draft = network ? (drafts[network.name] ?? original) : null;
  const dirtyNames = useMemo(
    () =>
      Object.entries(drafts)
        .filter(([name, d]) => {
          const n = networks?.find((x) => x.name === name);
          const base = n ? draftFrom(n) : null;
          return base !== null && !sameDraft(base, d);
        })
        .map(([name]) => name),
    [drafts, networks],
  );

  const edit = (patch: Partial<Draft>) => {
    if (!network || !draft) return;
    setDrafts((all) => ({ ...all, [network.name]: { ...draft, ...patch } }));
  };

  const run = async (action: () => Promise<unknown>, title: string) => {
    setBusy(true);
    try {
      await action();
    } catch (err) {
      notifyError(title, err);
    } finally {
      setBusy(false);
      await load();
    }
  };

  const apply = async (): Promise<boolean> => {
    let ok = true;
    setBusy(true);
    for (const name of dirtyNames) {
      const result = settingsFrom(drafts[name] as Draft);
      if ("error" in result) {
        notifyError(name, new Error(t(`networks.invalid.${result.error}`)));
        ok = false;
        continue;
      }
      try {
        const plan = await api.networkPlan(name, result.settings);
        if (plan.restart && plan.running.length > 0) {
          // Asked first; the other networks wait for the answer.
          setPending({
            kind: "stop",
            name,
            settings: result.settings,
            running: plan.running,
            force: false,
          });
          setBusy(false);
          return false;
        }
        await api.updateNetwork(name, result.settings);
      } catch (err) {
        notifyError(t("networks.applyFailed", { name }), err);
        ok = false;
      }
    }
    setBusy(false);
    await load();
    return ok;
  };

  const applyStopping = async (name: string, settings: NetworkSettings, force: boolean) => {
    setBusy(true);
    try {
      await api.updateNetwork(name, settings, force ? "poweroff" : "shutdown");
      setDrafts((all) => Object.fromEntries(Object.entries(all).filter(([n]) => n !== name)));
    } catch (err) {
      if (err instanceof ApiError && err.code === "net.vms_still_running") {
        setBusy(false);
        setPending({ kind: "stop", name, settings, running: [], force: true });
        return;
      }
      notifyError(t("networks.applyFailed", { name }), err);
    }
    setBusy(false);
    await load();
  };

  const add = () =>
    run(async () => {
      const suggestion = await api.networkSuggestion();
      const created = await api.createNetwork({
        number: suggestion.number,
        kind: "host_only",
        subnet: suggestion.subnet,
        host_adapter: true,
        dhcp: suggestion.dhcp,
        autostart: true,
      });
      setSelected(created.name);
    }, t("networks.add"));

  const exportAll = () =>
    run(async () => {
      const data = await api.exportNetworks();
      await saveTextFile(
        "kvm-studio-networks.json",
        JSON.stringify(data, null, 2),
        "application/json",
      );
    }, t("networks.export"));

  const importFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    void run(async () => {
      const data = JSON.parse(await file.text()) as NetworkImport;
      const report = await api.importNetworks(data);
      notify(
        t("networks.imported", { count: report.created.length }),
        report.skipped.length ? t("networks.skipped", { names: report.skipped.join(", ") }) : "",
      );
    }, t("networks.import"));
  };

  // The VMs that use it are named before anything is asked.
  const askDelete = (target: Network) => {
    setBusy(true);
    api
      .labMap()
      .then((map) => {
        const users = map.vms.filter((vm) => vm.nics.some((nic) => nic.network === target.name));
        setPending({ kind: "delete", network: target, users: users.map((vm) => vm.name) });
      })
      .catch((err: unknown) => notifyError(t("networks.remove"), err))
      .finally(() => setBusy(false));
  };

  const kindLabel = (n: Network, d: Draft | null) =>
    d
      ? t(`networks.kind.${d.kind}`)
      : n.kind === "bridged"
        ? t("networks.kind.bridged")
        : t("networks.kind.other", { mode: n.forward_mode ?? "?" });

  const cidr = draft ? joinCidr(draft.ip, draft.mask) : null;
  // Without a choice of addressing, every network has its own DHCP server and
  // a NAT cannot do without it.
  const { network_addressing: addressing } = features();
  const effectiveAdapter = draft
    ? !addressing || draft.kind !== "host_only" || draft.hostAdapter
    : false;

  return (
    <>
      <Dialog
        open
        width={760}
        onOpenChange={(open) => !open && onClose()}
        title={t("networks.title")}
        extraButtons={
          <>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => setPending({ kind: "defaults" })}
            >
              {t("networks.restore")}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => fileInput.current?.click()}
            >
              {t("networks.import")}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => void exportAll()}
            >
              {t("networks.export")}
            </button>
          </>
        }
        buttons={
          <>
            <button
              type="button"
              className="button button-primary"
              disabled={busy}
              onClick={() => void apply().then((ok) => ok && onClose())}
            >
              {t("common.ok")}
            </button>
            <button type="button" className="button" onClick={onClose}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy || dirtyNames.length === 0}
              onClick={() => void apply()}
            >
              {t("common.apply")}
            </button>
          </>
        }
      >
        <input
          ref={fileInput}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={importFile}
        />
        <div className="list net-table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("networks.col.name")}</th>
                <th>{t("networks.col.type")}</th>
                <th>{t("networks.col.external")}</th>
                <th>{t("networks.col.host")}</th>
                <th>{t("networks.col.dhcp")}</th>
                <th>{t("networks.col.subnet")}</th>
              </tr>
            </thead>
            <tbody>
              {(networks ?? []).map((n) => {
                const d = drafts[n.name] ?? draftFrom(n);
                const adapter =
                  !addressing || (d ? d.kind !== "host_only" || d.hostAdapter : n.host_ip !== null);
                const subnet = d ? (joinCidr(d.ip, d.mask) ?? (adapter ? "?" : "-")) : n.subnet;
                return (
                  <tr
                    key={n.name}
                    className={n.name === selected ? "selected" : undefined}
                    aria-selected={n.name === selected}
                    onClick={() => setSelected(n.name)}
                  >
                    <td>
                      {n.name}
                      {!n.active && <span className="muted"> ({t("networks.stopped")})</span>}
                    </td>
                    <td>{kindLabel(n, d)}</td>
                    <td>
                      {(d?.kind ?? n.forward_mode) === "nat"
                        ? "NAT"
                        : n.kind === "bridged"
                          ? n.interface
                          : n.kind === "other"
                            ? n.forward_mode
                            : (d?.kind ?? n.kind) === "routed"
                              ? t("networks.kind.routed")
                              : "-"}
                    </td>
                    <td>{adapter && addressing ? t("networks.connected") : "-"}</td>
                    <td>
                      {(d ? d.dhcpEnabled && adapter : n.dhcp !== null)
                        ? t("networks.enabled")
                        : "-"}
                    </td>
                    <td>{subnet ? subnet.split("/")[0] : "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="net-row-buttons">
          <button
            type="button"
            className="button net-first-button"
            onClick={() => setPending({ kind: "check" })}
          >
            {t("networks.check.open")}
          </button>
          <button type="button" className="button" disabled={busy} onClick={() => void add()}>
            {t("networks.add")}
          </button>
          {features().bridged_network && (
            <button
              type="button"
              className="button"
              disabled={busy || !networks || networks.some((n) => n.kind === "bridged")}
              onClick={() => setPending({ kind: "bridged", name: BRIDGED_NAME, card: null })}
            >
              {t("networks.addBridged")}
            </button>
          )}
          <button
            type="button"
            className="button"
            disabled={busy || !network}
            onClick={() => network && askDelete(network)}
          >
            {t("networks.remove")}
          </button>
          <button
            type="button"
            className="button"
            disabled={busy || !network}
            onClick={() => network && setPending({ kind: "rename", network })}
          >
            {t("networks.rename")}
          </button>
        </div>

        {network && (
          <fieldset className="group net-panel">
            <legend>{t("networks.info", { name: network.name })}</legend>
            {network.kind === "bridged" ? (
              <>
                <p>
                  {t("networks.bridged.joins", { card: network.interface })}{" "}
                  <button
                    type="button"
                    className="button net-inline-button"
                    disabled={busy}
                    onClick={() =>
                      setPending({
                        kind: "bridged",
                        name: network.name,
                        card: network.interface ?? null,
                      })
                    }
                  >
                    {t("networks.bridged.change")}
                  </button>
                </p>
                <p className="muted">{t("networks.bridged.hostHint")}</p>
              </>
            ) : !draft ? (
              <p className="muted">{t("networks.notEditable", { mode: network.forward_mode })}</p>
            ) : (
              <>
                <label className="check">
                  <input
                    type="radio"
                    checked={draft.kind === "nat"}
                    onChange={() => edit({ kind: "nat" })}
                  />
                  {t("networks.natLabel")}
                  {draft.kind === "nat" && network.kind === "nat" && (
                    <button
                      type="button"
                      className="button net-inline-button"
                      onClick={() => setPending({ kind: "nat", network })}
                    >
                      {t("networks.natSettings")}
                    </button>
                  )}
                </label>
                {features().routed_network && (
                  <label className="check">
                    <input
                      type="radio"
                      checked={draft.kind === "routed"}
                      onChange={() => edit({ kind: "routed" })}
                    />
                    {t("networks.routedLabel")}
                  </label>
                )}
                {draft.kind === "routed" && (
                  <p className="check-hint">{t("networks.routedHint")}</p>
                )}
                <label className="check">
                  <input
                    type="radio"
                    checked={draft.kind === "host_only"}
                    onChange={() => edit({ kind: "host_only" })}
                  />
                  {t("networks.hostOnlyLabel")}
                </label>
                <hr />
                {addressing && (
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={effectiveAdapter}
                      disabled={draft.kind !== "host_only"}
                      onChange={(e) => edit({ hostAdapter: e.target.checked })}
                    />
                    {t("networks.hostAdapter")}
                  </label>
                )}
                {addressing && network.bridge && (
                  <p className="check-hint">
                    {t("networks.bridgeName", { bridge: network.bridge })}
                  </p>
                )}
                <label className="check">
                  <input
                    type="checkbox"
                    checked={draft.dhcpEnabled && effectiveAdapter}
                    disabled={!effectiveAdapter || (!addressing && draft.kind === "nat")}
                    onChange={(e) => {
                      const range = cidr ? defaultDhcp(cidr) : null;
                      edit({
                        dhcpEnabled: e.target.checked,
                        ...(e.target.checked && !draft.dhcpStart && range
                          ? { dhcpStart: range.start, dhcpEnd: range.end }
                          : {}),
                      });
                    }}
                  />
                  {t("networks.dhcp")}
                  {addressing && draft.dhcpEnabled && effectiveAdapter && (
                    <button
                      type="button"
                      className="button net-inline-button"
                      onClick={() => setPending({ kind: "dhcp", network })}
                    >
                      {t("networks.dhcpSettings")}
                    </button>
                  )}
                  {features().dhcp_reservations && network.dhcp && draft.dhcpEnabled && (
                    <button
                      type="button"
                      className="button"
                      onClick={() => setPending({ kind: "reservations", network })}
                    >
                      {t("networks.reservations.open")}
                    </button>
                  )}
                </label>
                {!effectiveAdapter && (
                  <p className="check-hint">{t("networks.dhcpNeedsAdapter")}</p>
                )}
                {draft.dhcpEnabled && effectiveAdapter && (
                  <div className="net-grid net-indent">
                    <label>
                      {t("networks.dhcpStart")}
                      <input
                        type="text"
                        value={draft.dhcpStart}
                        onChange={(e) => edit({ dhcpStart: e.target.value })}
                      />
                    </label>
                    <label>
                      {t("networks.dhcpEnd")}
                      <input
                        type="text"
                        value={draft.dhcpEnd}
                        onChange={(e) => edit({ dhcpEnd: e.target.value })}
                      />
                    </label>
                  </div>
                )}
                {features().vlans && (
                  <>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={draft.vlans}
                        onChange={(e) => edit({ vlans: e.target.checked })}
                      />
                      {t("networks.vlans")}
                    </label>
                    {draft.vlans && <p className="check-hint">{t("networks.vlansHint")}</p>}
                  </>
                )}
                <div className="net-grid">
                  <label>
                    {t("networks.subnetIp")}
                    <input
                      type="text"
                      value={draft.ip}
                      disabled={!effectiveAdapter}
                      onChange={(e) => edit({ ip: e.target.value, hostIp: "" })}
                    />
                  </label>
                  <label>
                    {t("networks.subnetMask")}
                    <input
                      type="text"
                      value={draft.mask}
                      disabled={!effectiveAdapter}
                      onChange={(e) => edit({ mask: e.target.value, hostIp: "" })}
                    />
                  </label>
                </div>
                {effectiveAdapter && cidr === null && (
                  <p className="field-error">{t("networks.invalid.subnet")}</p>
                )}
                {addressing && effectiveAdapter && cidr !== null && (
                  <div className="net-grid">
                    <label>
                      <span className="net-label-help">
                        {t("networks.hostIp")}
                        <Info
                          aria-label={t(
                            draft.kind === "host_only"
                              ? "networks.hostIpHint"
                              : "networks.hostIpNat",
                          )}
                          role="img"
                        >
                          <title>
                            {t(
                              draft.kind === "host_only"
                                ? "networks.hostIpHint"
                                : "networks.hostIpNat",
                            )}
                          </title>
                        </Info>
                      </span>
                      <input
                        type="text"
                        value={draft.hostIp}
                        placeholder={firstHost(cidr)}
                        onChange={(e) => edit({ hostIp: e.target.value })}
                      />
                    </label>
                  </div>
                )}
                {effectiveAdapter &&
                  cidr !== null &&
                  draft.dhcpEnabled &&
                  (() => {
                    const fitted = fittedRange(draft, cidr);
                    return fitted.start !== draft.dhcpStart.trim() ||
                      fitted.end !== draft.dhcpEnd.trim() ? (
                      <p className="check-hint">
                        {t("networks.rangeMoved", { start: fitted.start, end: fitted.end })}
                      </p>
                    ) : null;
                  })()}
              </>
            )}
            <div className="net-state">
              <label className="check">
                <input
                  type="checkbox"
                  checked={network.active}
                  disabled={busy}
                  onChange={(e) =>
                    void run(
                      () => api.setNetworkState(network.name, { active: e.target.checked }),
                      network.name,
                    )
                  }
                />{" "}
                {t("networks.started")}
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={network.autostart}
                  disabled={busy || !network.persistent}
                  onChange={(e) =>
                    void run(
                      () => api.setNetworkState(network.name, { autostart: e.target.checked }),
                      network.name,
                    )
                  }
                />{" "}
                {t("networks.autostart")}
              </label>
            </div>
          </fieldset>
        )}
      </Dialog>

      {pending?.kind === "bridged" && (
        <BridgedDialog
          name={pending.name}
          card={pending.card}
          onDone={() => {
            setSelected(pending.name);
            setPending(null);
            void load();
          }}
          onClose={() => setPending(null)}
        />
      )}
      {pending?.kind === "nat" && (
        <NatSettingsDialog network={pending.network} onClose={() => setPending(null)} />
      )}
      {pending?.kind === "dhcp" && draft && (
        <DhcpSettingsDialog
          network={pending.network}
          draft={draft}
          onSave={edit}
          onClose={() => setPending(null)}
        />
      )}
      {pending?.kind === "check" && <DiagnosisDialog onClose={() => setPending(null)} />}
      {pending?.kind === "reservations" && (
        <ReservationsDialog network={pending.network} onClose={() => setPending(null)} />
      )}
      {pending?.kind === "delete" && pending.users.length > 0 && (
        <Dialog
          open
          width={460}
          onOpenChange={(open) => !open && setPending(null)}
          title={t("networks.remove")}
          buttons={
            <button
              type="button"
              className="button button-primary"
              onClick={() => setPending(null)}
            >
              {t("common.close")}
            </button>
          }
        >
          <p>{t("networks.stillUsed", { name: pending.network.name })}</p>
          <ul>
            {pending.users.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </Dialog>
      )}
      {pending?.kind === "stop" && (
        <ConfirmDialog
          title={t("networks.restartTitle", { name: pending.name })}
          message={
            pending.force
              ? t("networks.restartForce", { name: pending.name })
              : t("networks.restartStop", {
                  name: pending.name,
                  names: pending.running.join(", "),
                })
          }
          confirmLabel={pending.force ? t("networks.powerOffApply") : t("networks.stopApply")}
          danger
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const { name, settings, force } = pending;
            setPending(null);
            void applyStopping(name, settings, force);
          }}
        />
      )}
      {pending?.kind === "delete" && pending.users.length === 0 && (
        <ConfirmDialog
          title={t("networks.remove")}
          message={t("networks.confirmRemove", { name: pending.network.name })}
          confirmLabel={t("networks.remove")}
          danger
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const name = pending.network.name;
            setPending(null);
            void run(() => api.deleteNetwork(name), t("networks.remove"));
          }}
        />
      )}
      {pending?.kind === "rename" && (
        <PromptDialog
          title={t("networks.rename")}
          label={t("networks.newName")}
          initial={pending.network.name}
          confirmLabel={t("rename.confirm")}
          validate={(value) => (NAME_RE.test(value) ? null : t("networks.invalid.name"))}
          onSubmit={(value) =>
            api.renameNetwork(pending.network.name, value).then(() => {
              setSelected(value);
              setPending(null);
              return load();
            })
          }
          onClose={() => setPending(null)}
        />
      )}
      {pending?.kind === "defaults" && (
        <ConfirmDialog
          title={t("networks.restore")}
          message={t("networks.confirmRestore")}
          confirmLabel={t("networks.restore")}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            setPending(null);
            void run(() => api.restoreDefaultNetworks(), t("networks.restore"));
          }}
        />
      )}
    </>
  );
}
