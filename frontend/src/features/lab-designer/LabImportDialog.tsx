import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type LabFile, type LabPlan, type Network } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { NetworkOptions } from "../../components/NetworkOptions";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatMemory } from "../../i18n/units";
import { features } from "../../platform/features";
import { openLink } from "../../platform/links";
import { baseName } from "../../platform/paths";
import { ownRegion } from "../easy-install/regions";
import { IsoPicker } from "../iso-picker/IsoPicker";
import "./LabDesigner.css";
import { textsOf } from "./texts";

interface Image {
  path: string;
  /** Its system can install itself. */
  known: boolean;
}

/** What cannot be made here: another network has to be chosen. */
const NOT_AS_PLANNED = ["subnet", "no_bridged", "not_here"];

/** What a lab would make here, and the few things only the person knows. */
export function LabImportDialog({
  plan,
  onStarted,
  onClose,
}: {
  plan: LabPlan;
  onStarted: (folder: string) => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const lab: LabFile = plan.lab;
  const texts = textsOf(lab, i18n.language);
  const [networks, setNetworks] = useState<Network[]>([]);
  const [regions, setRegions] = useState<string[]>([]);
  const [folder, setFolder] = useState(texts.title.replace(/[^\p{L}\p{N} ._-]+/gu, " ").trim());
  const [joined, setJoined] = useState<Record<string, string>>({});
  const [images, setImages] = useState<Record<string, Image>>({});
  const [picking, setPicking] = useState<string | null>(null);
  const [unattended, setUnattended] = useState(true);
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [region, setRegion] = useState("en-US");
  const [scripts, setScripts] = useState(true);
  const [shown, setShown] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api
      .networks()
      .then((n) => !gone && setNetworks(n))
      .catch(() => undefined);
    if (features().easy_install) {
      api
        .easyRegions()
        .then((r) => {
          if (gone) return;
          setRegions(r);
          setRegion(ownRegion(r));
        })
        .catch(() => undefined);
    }
    return () => {
      gone = true;
    };
  }, []);

  const choose = (path: string) => {
    const name = picking;
    setPicking(null);
    if (!name) return;
    const system = lab.vms.find((vm) => vm.name === name)?.profile;
    // The others of the same system take it too, unless they have their own.
    const same = lab.vms.filter((vm) => vm.profile === system && !images[vm.name]);
    const give = (known: boolean) =>
      setImages((all) => ({
        ...all,
        ...Object.fromEntries(
          [name, ...same.map((vm) => vm.name)].map((n) => [n, { path, known }]),
        ),
      }));
    if (!features().easy_install) {
      give(false);
      return;
    }
    api.easyMedia(path).then(
      () => give(true),
      () => give(false),
    );
  };

  const alone = Object.entries(images)
    .filter(([, image]) => image.known)
    .map(([name]) => name);
  const installs = unattended && alone.length > 0;
  const blocked = plan.networks.some((n) => NOT_AS_PLANNED.includes(n.action) && !joined[n.name]);
  const ready = folder.trim() !== "" && !blocked && (!installs || (user !== "" && password !== ""));

  const build = async () => {
    setBusy(true);
    try {
      const task = await api.importLab({
        lab,
        folder: folder.trim(),
        networks: Object.fromEntries(Object.entries(joined).filter(([, to]) => to)),
        images: Object.fromEntries(Object.entries(images).map(([name, i]) => [name, i.path])),
        unattended: installs ? alone : [],
        account: installs ? { user, password, region } : null,
        scripts,
      });
      const label = t("labs.building", { name: texts.title });
      track(task, label, t("labs.built", { name: texts.title }));
      onStarted(folder.trim());
    } catch (err) {
      notifyError(t("labs.import"), err);
      setBusy(false);
    }
  };

  const total = {
    memory: lab.vms.reduce((sum, vm) => sum + vm.memory_mib, 0),
    disk: lab.vms.reduce((sum, vm) => sum + vm.disk_gib, 0),
  };

  return (
    <>
      <Dialog
        open
        width={820}
        onOpenChange={(open) => !open && !busy && onClose()}
        title={t("labs.importTitle", { name: texts.title })}
        buttons={
          <>
            <button
              type="button"
              className="button button-primary"
              disabled={!ready || busy}
              onClick={() => void build()}
            >
              {t("labs.build")}
            </button>
            <button type="button" className="button" disabled={busy} onClick={onClose}>
              {t("common.cancel")}
            </button>
          </>
        }
      >
        {texts.summary && <p>{texts.summary}</p>}
        {texts.description && <pre className="lab-description">{texts.description}</pre>}
        <label className="lab-field lab-into">
          {t("labs.into")}
          <input
            type="text"
            maxLength={100}
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
          />
        </label>

        <h3>{t("labs.networks")}</h3>
        <table className="table table-controls">
          <tbody>
            {plan.networks.map((n) => {
              const from = lab.networks.find((x) => x.name === n.name);
              const wrong = NOT_AS_PLANNED.includes(n.action) && !joined[n.name];
              return (
                <tr key={n.name}>
                  <td>{n.name}</td>
                  <td className="muted">{from?.subnet ?? "-"}</td>
                  <td className={wrong ? "field-error" : undefined}>
                    {joined[n.name]
                      ? t("labs.plan.join", { name: joined[n.name] })
                      : t(`labs.plan.${n.action}`, { name: n.here, detail: n.detail })}
                  </td>
                  <td>
                    <select
                      aria-label={t("labs.insteadOf", { name: n.name })}
                      value={joined[n.name] ?? ""}
                      onChange={(e) => setJoined({ ...joined, [n.name]: e.target.value })}
                    >
                      <option value="">{t("labs.asPlanned")}</option>
                      <NetworkOptions networks={networks} />
                    </select>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        <h3>{t("labs.machines")}</h3>
        <p className="muted">
          {t("labs.total", { memory: formatMemory(total.memory), disk: total.disk })}{" "}
          {t("labs.imageHint")}
        </p>
        <table className="table table-controls">
          <tbody>
            {lab.vms.map((vm, i) => (
              <tr key={vm.name}>
                <td title={vm.role}>{plan.vms[i]?.here ?? vm.name}</td>
                <td className="muted">
                  {t(`wizard.profile.${vm.profile}`)},{" "}
                  {t("labs.resources", { memory: formatMemory(vm.memory_mib), vcpus: vm.vcpus })},{" "}
                  {t("labs.disk", { count: vm.disk_gib })}
                </td>
                <td title={images[vm.name]?.path}>
                  {images[vm.name] ? baseName(images[vm.name]?.path ?? "") : t("wizard.noIso")}
                </td>
                <td className="lab-row-buttons">
                  <button type="button" className="button" onClick={() => setPicking(vm.name)}>
                    {t("wizard.chooseIso")}
                  </button>
                  {vm.image && (
                    <button
                      type="button"
                      className="link-button"
                      title={vm.image}
                      onClick={() => openLink(vm.image)}
                    >
                      {t("labs.whereImage")}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        {alone.length > 0 && (
          <fieldset className="group">
            <legend>
              <label className="check">
                <input
                  type="checkbox"
                  checked={unattended}
                  onChange={(e) => setUnattended(e.target.checked)}
                />
                {t("labs.unattended")}
              </label>
            </legend>
            {unattended && (
              <div className="net-form">
                <p className="muted lab-wide">
                  {t("labs.unattendedHint", { names: alone.join(", ") })}
                </p>
                <label>
                  {t("easy.account")}
                  <input
                    type="text"
                    maxLength={32}
                    autoComplete="off"
                    value={user}
                    onChange={(e) => setUser(e.target.value)}
                  />
                </label>
                <label>
                  {t("easy.password")}
                  <input
                    type="password"
                    maxLength={127}
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
                <label>
                  {t("easy.region")}
                  <select value={region} onChange={(e) => setRegion(e.target.value)}>
                    {regions.map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </fieldset>
        )}

        {(lab.scripts ?? []).length > 0 && (
          <>
            <h3>
              <label className="check">
                <input
                  type="checkbox"
                  checked={scripts}
                  onChange={(e) => setScripts(e.target.checked)}
                />
                {t("labs.scripts")}
              </label>
            </h3>
            <p className="muted">{t("labs.scriptsHint")}</p>
            <ul className="lab-scripts">
              {(lab.scripts ?? []).map((script) => (
                <li key={script.name}>
                  <button
                    type="button"
                    className="link-button"
                    aria-expanded={shown === script.name}
                    onClick={() => setShown(shown === script.name ? null : script.name)}
                  >
                    {script.name}
                  </button>{" "}
                  <span className="muted">{script.description}</span>
                  {shown === script.name && <pre className="mono">{script.body}</pre>}
                </li>
              ))}
            </ul>
          </>
        )}
      </Dialog>
      {picking && <IsoPicker onPick={choose} onClose={() => setPicking(null)} />}
    </>
  );
}
