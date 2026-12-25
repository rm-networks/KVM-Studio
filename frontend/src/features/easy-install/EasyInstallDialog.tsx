import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  type EasyMedia,
  type LibraryInfo,
  type Network,
  type ProfileInfo,
  type VmSummary,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { baseName } from "../../platform/paths";
import { NetworkOptions } from "../../components/NetworkOptions";
import { IsoPicker } from "../iso-picker/IsoPicker";
import { isValidName } from "../library/names";
import { defaultNics, uniqueName } from "../wizard/defaults";
import "./EasyInstallDialog.css";

interface Props {
  library: LibraryInfo | null;
  vms: VmSummary[];
  initialFolder?: string;
  onCreated: (uuid: string, name: string) => void;
  onClose: () => void;
}

const isWindows = (media: EasyMedia) => media.system.startsWith("windows");

/** The region of this list closest to the language of the browser. */
function ownRegion(regions: string[]): string {
  const own = navigator.language;
  return (
    regions.find((r) => r === own) ??
    regions.find((r) => r.startsWith(`${own.slice(0, 2)}-`)) ??
    "en-US"
  );
}

/** A VM whose system installs itself: an image, an account, and nothing else to answer. */
export function EasyInstallDialog({ library, vms, initialFolder = "", onCreated, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { notifyError } = useNotifier();
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [networks, setNetworks] = useState<Network[]>([]);
  const [regions, setRegions] = useState<string[]>([]);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);

  const [iso, setIso] = useState<string | null>(null);
  const [media, setMedia] = useState<EasyMedia | null>(null);
  const [edition, setEdition] = useState(1);
  const [name, setName] = useState("");
  const [folder, setFolder] = useState(initialFolder);
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [region, setRegion] = useState("en-US");
  const [productKey, setProductKey] = useState("");
  const [ssh, setSsh] = useState(false);
  const [memory, setMemory] = useState(4096);
  const [vcpus, setVcpus] = useState(2);
  const [disk, setDisk] = useState(25);
  const [network, setNetwork] = useState("");

  const taken = useMemo(() => new Set(vms.map((v) => v.name)), [vms]);
  const places = useMemo(
    () => new Intl.DisplayNames([i18n.language], { type: "language" }),
    [i18n.language],
  );

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.profiles(), api.networks(), api.easyRegions()])
      .then(([p, n, r]) => {
        if (cancelled) return;
        setProfiles(p);
        setNetworks(n);
        setRegions(r);
        setRegion(ownRegion(r));
      })
      .catch((err: unknown) => !cancelled && notifyError(t("easy.title"), err));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once
  }, []);

  const choose = (path: string) => {
    setPicking(false);
    setIso(path);
    setMedia(null);
    setReading(true);
    api
      .easyMedia(path)
      .then((found) => {
        setMedia(found);
        // A server with a desktop, when there is a choice.
        const desktop = found.editions.find((e) => e.name.includes("Desktop Experience"));
        setEdition((desktop ?? found.editions[0])?.index ?? 1);
        const profile = profiles.find((p) => p.id === (isWindows(found) ? found.system : "linux"));
        if (profile) {
          setMemory(profile.memory_mib);
          setVcpus(profile.vcpus);
          setDisk(profile.disk_gib);
          setNetwork(defaultNics(profile, networks)[0]?.network ?? "");
        }
        setName(
          uniqueName(isWindows(found) ? found.name : t(`easy.system.${found.system}`), taken),
        );
      })
      .catch((err: unknown) => notifyError(t("easy.title"), err))
      .finally(() => setReading(false));
  };

  const windows = media !== null && isWindows(media);
  const nameValid = isValidName(name) && !taken.has(name);
  const ready =
    media !== null &&
    !!library?.root &&
    nameValid &&
    user !== "" &&
    password !== "" &&
    password === again &&
    memory >= 64 &&
    vcpus >= 1 &&
    disk >= 10;

  const install = async () => {
    if (!ready || busy || iso === null) return;
    setBusy(true);
    try {
      const { uuid } = await api.easyInstall({
        iso,
        name,
        folder,
        memory_mib: memory,
        vcpus,
        disk_gib: disk,
        network: network || null,
        user,
        password,
        region,
        edition,
        product_key: windows ? productKey : "",
        ssh: !windows && ssh,
      });
      onCreated(uuid, name);
      onClose();
    } catch (err) {
      notifyError(t("wizard.failed", { name }), err);
      setBusy(false);
    }
  };

  const number = (label: string, value: number, change: (n: number) => void, max: number) => (
    <>
      <span>{label}</span>
      <input
        type="number"
        min={1}
        max={max}
        aria-label={label}
        value={value}
        onChange={(e) => change(Number(e.target.value))}
      />
    </>
  );

  return (
    <>
      <Dialog
        open
        onOpenChange={(open) => !open && !busy && onClose()}
        title={t("easy.title")}
        width={620}
        buttons={
          <>
            <button
              type="button"
              className="button button-primary"
              disabled={!ready || busy}
              onClick={() => void install()}
            >
              {t(busy ? "easy.installing" : "easy.install")}
            </button>
            <button type="button" className="button" disabled={busy} onClick={onClose}>
              {t("common.cancel")}
            </button>
          </>
        }
      >
        <p className="dialog-muted">{t("easy.intro")}</p>
        {library && !library.root && <p className="note note-error">{t("wizard.noLibrary")}</p>}
        <div className="form easy-form">
          <span>{t("easy.image")}</span>
          <span className="row">
            <span className="mono easy-image" title={iso ?? undefined}>
              {iso ? baseName(iso) : t("wizard.noIso")}
            </span>
            <button type="button" className="button" onClick={() => setPicking(true)}>
              {t("wizard.chooseIso")}
            </button>
          </span>
          {reading && <span className="easy-wide dialog-muted">{t("easy.reading")}</span>}
          {media && (
            <>
              <span className="easy-wide">{t("easy.found", { name: media.name })}</span>
              {media.editions.length > 1 && (
                <>
                  <span>{t("easy.edition")}</span>
                  <select
                    aria-label={t("easy.edition")}
                    value={edition}
                    onChange={(e) => setEdition(Number(e.target.value))}
                  >
                    {media.editions.map((e) => (
                      <option key={e.index} value={e.index}>
                        {e.name}
                      </option>
                    ))}
                  </select>
                </>
              )}
              <span>{t("wizard.vmName")}</span>
              <input
                type="text"
                maxLength={64}
                aria-label={t("wizard.vmName")}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              {name !== "" && !nameValid && (
                <p className="easy-wide field-error">
                  {t(taken.has(name) ? "errors.vm.exists" : "rename.invalid")}
                </p>
              )}
              <span>{t("wizard.folder")}</span>
              <select
                aria-label={t("wizard.folder")}
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
              >
                <option value="">{t("library.myComputer")}</option>
                {(library?.folders ?? []).map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
              <span>{t("easy.account")}</span>
              <input
                type="text"
                maxLength={32}
                autoComplete="off"
                aria-label={t("easy.account")}
                value={user}
                onChange={(e) => setUser(e.target.value)}
              />
              <span>{t("easy.password")}</span>
              <input
                type="password"
                maxLength={127}
                autoComplete="new-password"
                aria-label={t("easy.password")}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <span>{t("easy.confirm")}</span>
              <input
                type="password"
                maxLength={127}
                autoComplete="new-password"
                aria-label={t("easy.confirm")}
                value={again}
                onChange={(e) => setAgain(e.target.value)}
              />
              {again !== "" && again !== password && (
                <p className="easy-wide field-error">{t("easy.mismatch")}</p>
              )}
              {media.system === "windows-server" && (
                <p className="easy-wide dialog-muted">{t("easy.serverPassword")}</p>
              )}
              <span>{t("easy.region")}</span>
              <select
                aria-label={t("easy.region")}
                value={region}
                onChange={(e) => setRegion(e.target.value)}
              >
                {regions.map((r) => (
                  <option key={r} value={r}>
                    {places.of(r)}
                  </option>
                ))}
              </select>
              {windows && (
                <>
                  <p className="easy-wide dialog-muted">{t("easy.language")}</p>
                  <span>{t("easy.key")}</span>
                  <input
                    type="text"
                    maxLength={29}
                    autoComplete="off"
                    placeholder={t("easy.keyHint")}
                    aria-label={t("easy.key")}
                    value={productKey}
                    onChange={(e) => setProductKey(e.target.value)}
                  />
                </>
              )}
              {number(t("easy.memory"), memory, setMemory, 4 * 1024 * 1024)}
              {number(t("easy.processors"), vcpus, setVcpus, 512)}
              {number(`${t("wizard.diskSize")} (${t("units.gb")})`, disk, setDisk, 16384)}
              <span>{t("easy.networkCard")}</span>
              <select
                aria-label={t("easy.networkCard")}
                value={network}
                onChange={(e) => setNetwork(e.target.value)}
              >
                <option value="">{t("easy.noNetwork")}</option>
                <NetworkOptions networks={networks} />
              </select>
              {!windows && (
                <label className="easy-wide check">
                  <input type="checkbox" checked={ssh} onChange={(e) => setSsh(e.target.checked)} />
                  {t("easy.ssh")}
                </label>
              )}
            </>
          )}
        </div>
        {media && (
          <>
            {!media.guest_tools && <p className="note note-warn">{t("easy.noTools")}</p>}
            {!windows && network !== "" && (
              <p className="dialog-muted">
                {t(media.system === "fedora" ? "easy.fedoraNetwork" : "easy.agentNetwork")}
              </p>
            )}
            <p className="dialog-muted">{t("easy.after")}</p>
          </>
        )}
      </Dialog>
      {picking && <IsoPicker onPick={choose} onClose={() => setPicking(false)} />}
    </>
  );
}
