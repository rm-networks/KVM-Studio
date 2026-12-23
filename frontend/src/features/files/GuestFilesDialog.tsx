import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, type TaskInfo } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { baseName, isAbsolutePath } from "../../platform/paths";
import { BrowseButton } from "./BrowseButton";

/** How files reach the guest: a VM of this computer, or one of a server. */
export interface GuestFilesAccess {
  send: (path: string, folder: string, replace: boolean) => Promise<TaskInfo>;
  fetch: (path: string, folder: string) => Promise<TaskInfo>;
}

interface Props {
  name: string;
  access: GuestFilesAccess;
  onClose: () => void;
}

const FOLDERS = ["/tmp", "C:\\Users\\Public\\Desktop"];

/** Copies one file between this computer and a running VM, through its guest agent. */
export function GuestFilesDialog({ name, access, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const [way, setWay] = useState<"send" | "fetch">("send");
  const [here, setHere] = useState("");
  const [there, setThere] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const exists = error?.code === "guest.file_exists";

  const start = (replace: boolean) => {
    setBusy(true);
    setError(null);
    const file = baseName(way === "send" ? here : there);
    const work = way === "send" ? access.send(here, there, replace) : access.fetch(there, here);
    work.then(
      (task) => {
        track(
          task,
          t("guestFiles.task", { file, name }),
          t(way === "send" ? "guestFiles.sent" : "guestFiles.fetched", { file, name }),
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
    setHere("");
    setThere("");
    setError(null);
  };

  const hereField = (
    <>
      <label htmlFor="guest-files-here">
        {t(way === "send" ? "guestFiles.file" : "guestFiles.folder")}
      </label>
      <div className="field-with-button">
        <input
          id="guest-files-here"
          type="text"
          value={here}
          onChange={(e) => setHere(e.target.value)}
        />
        <BrowseButton
          key={way}
          kind={way === "send" ? "file" : "folder"}
          start={here || null}
          title={t(way === "send" ? "guestFiles.file" : "guestFiles.folder")}
          onPick={setHere}
        />
      </div>
    </>
  );
  const thereField = (
    <>
      <label htmlFor="guest-files-there">
        {t(way === "send" ? "guestFiles.guestFolder" : "guestFiles.guestFile")}
      </label>
      <input
        id="guest-files-there"
        type="text"
        value={there}
        list={way === "send" ? "guest-files-folders" : undefined}
        placeholder={way === "send" ? FOLDERS.join("  |  ") : "/etc/fstab"}
        onChange={(e) => setThere(e.target.value)}
      />
      <datalist id="guest-files-folders">
        {FOLDERS.map((folder) => (
          <option key={folder} value={folder} />
        ))}
      </datalist>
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
            disabled={busy || !isAbsolutePath(here) || !there}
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
        {way === "send" ? (
          <>
            {hereField}
            {thereField}
          </>
        ) : (
          <>
            {thereField}
            {hereField}
          </>
        )}
      </div>
      <p className="muted">{t("guestFiles.hint")}</p>
      {error && <ErrorMessage error={error} />}
    </Dialog>
  );
}
