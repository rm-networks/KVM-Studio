import { useState } from "react";
import { useTranslation } from "react-i18next";

import { X } from "../../icons";
import { ApiError, type TaskInfo } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { takesFiles, usePastedFiles } from "../../platform/hostFiles";
import { baseName, folderOf, isAbsolutePath } from "../../platform/paths";
import { BrowseButton } from "./BrowseButton";
import { GuestAccountFields } from "./GuestAccountFields";
import { type GuestAccount, guestAccount, keepGuestAccount } from "./guestAccounts";
import "./GuestFilesDialog.css";

/** How files reach the guest: a VM of this computer, or one of a server. */
export interface GuestFilesAccess {
  send: (
    paths: string[],
    folder: string,
    replace: boolean,
    account: GuestAccount,
  ) => Promise<TaskInfo>;
  fetch: (paths: string[], folder: string, account: GuestAccount) => Promise<TaskInfo>;
  /** The VM whose guest asks for an account: ESXi has no agent of its own there. */
  account?: string;
}

interface Props {
  name: string;
  access: GuestFilesAccess;
  /** Files to send, dropped on the VM. */
  initial?: string[];
  onClose: () => void;
}

const FOLDERS = ["/tmp", "C:\\Users\\Public\\Desktop"];

/** Copies files between this computer and a running VM, through its guest agent. */
export function GuestFilesDialog({ name, access, initial = [], onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const [way, setWay] = useState<"send" | "fetch">("send");
  // To send: files and folders of this computer. To fetch: where they go.
  const [chosen, setChosen] = useState<string[]>(initial);
  const [here, setHere] = useState("");
  const [there, setThere] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [account, setAccount] = useState(() => guestAccount(access.account));
  const exists = error?.code === "guest.file_exists";

  // One path of the guest per line.
  const wanted = there
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const ready =
    (!access.account || account.user !== "") &&
    (way === "send"
      ? chosen.length > 0 && there !== ""
      : isAbsolutePath(here) && wanted.length > 0);
  const add = (path: string) => {
    setError(null);
    setChosen((all) => (all.includes(path) ? all : [...all, path]));
  };

  const addAll = (paths: string[] | null) => {
    if (way !== "send" || !paths) return;
    setError(null);
    setChosen((all) => [...new Set([...all, ...paths])]);
  };
  usePastedFiles(true, addAll, true);

  const start = (replace: boolean) => {
    setBusy(true);
    setError(null);
    const paths = way === "send" ? chosen : wanted;
    const file =
      paths.length === 1
        ? baseName(paths[0] as string)
        : t("guestFiles.several", { count: paths.length });
    const work =
      way === "send"
        ? access.send(paths, there, replace, account)
        : access.fetch(paths, here, account);
    work.then(
      (task) => {
        if (access.account) keepGuestAccount(access.account, account);
        track(
          task,
          t("guestFiles.task", { file, name }),
          (result) =>
            t(way === "send" ? "guestFiles.sent" : "guestFiles.fetched", { file, name }) +
            (result.verified ? "" : ` ${t("guestFiles.unverified")}`),
        );
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        setError(err instanceof ApiError ? err : new ApiError(0, "http.error", String(err)));
      },
    );
  };
  const choose = (next: "send" | "fetch") => {
    setWay(next);
    setChosen([]);
    setHere("");
    setThere("");
    setError(null);
  };

  const last = chosen.at(-1) ?? null;
  const sendFields = (
    <>
      <span>{t("guestFiles.chosen")}</span>
      <div {...takesFiles(addAll)}>
        <ul className="list guest-files-list" aria-label={t("guestFiles.chosen")}>
          {chosen.map((path) => (
            <li key={path}>
              <span title={path}>{path}</span>
              <button
                type="button"
                className="icon-button"
                aria-label={t("guestFiles.remove", { file: baseName(path) })}
                onClick={() => setChosen((all) => all.filter((p) => p !== path))}
              >
                <X aria-hidden />
              </button>
            </li>
          ))}
        </ul>
        <div className="guest-files-add">
          <BrowseButton
            kind="file"
            start={last}
            title={t("guestFiles.addFile")}
            label={t("guestFiles.addFile")}
            onPick={add}
          />
          <BrowseButton
            kind="folder"
            start={last && folderOf(last)}
            title={t("guestFiles.addFolder")}
            label={t("guestFiles.addFolder")}
            onPick={add}
          />
        </div>
      </div>
      <label htmlFor="guest-files-there">{t("guestFiles.guestFolder")}</label>
      <input
        id="guest-files-there"
        type="text"
        value={there}
        list="guest-files-folders"
        placeholder={FOLDERS.join("  |  ")}
        onChange={(e) => {
          setThere(e.target.value);
          setError(null);
        }}
      />
      <datalist id="guest-files-folders">
        {FOLDERS.map((folder) => (
          <option key={folder} value={folder} />
        ))}
      </datalist>
    </>
  );
  const fetchFields = (
    <>
      <label htmlFor="guest-files-there">{t("guestFiles.guestFiles")}</label>
      <textarea
        id="guest-files-there"
        rows={3}
        value={there}
        placeholder="/etc/fstab"
        onChange={(e) => setThere(e.target.value)}
      />
      <label htmlFor="guest-files-here">{t("guestFiles.folder")}</label>
      <div className="field-with-button">
        <input
          id="guest-files-here"
          type="text"
          value={here}
          onChange={(e) => setHere(e.target.value)}
        />
        <BrowseButton
          kind="folder"
          start={here || null}
          title={t("guestFiles.folder")}
          onPick={setHere}
        />
      </div>
    </>
  );

  return (
    <Dialog
      open
      width={620}
      onOpenChange={(open) => !open && onClose()}
      title={t("guestFiles.title", { name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !ready}
            onClick={() => start(exists)}
          >
            {t(exists ? "guestFiles.replace" : "guestFiles.copy")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {(["send", "fetch"] as const).map((id) => (
        <label key={id} className="check">
          <input type="radio" checked={way === id} onChange={() => choose(id)} />
          {t(`guestFiles.${id}`)}
        </label>
      ))}
      <div className="form">
        {way === "send" ? sendFields : fetchFields}
        {access.account && <GuestAccountFields account={account} onChange={setAccount} />}
      </div>
      <p className="muted">{t(access.account ? "guestFiles.hintTools" : "guestFiles.hint")}</p>
      {error && <ErrorMessage error={error} />}
    </Dialog>
  );
}
