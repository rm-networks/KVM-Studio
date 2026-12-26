import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  isEsxiId,
  type PveImage,
  type PveNode,
  type PveServer,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { BrowseButton } from "../files/BrowseButton";
import { formatSize } from "../../i18n/units";
import { shownName } from "./address";
import { usePve } from "./pveContext";
import { asError } from "./useNode";

interface Props {
  server: PveServer;
  node: string;
}

/** The end of an address, when it looks like the name of an image. */
const nameIn = (url: string) =>
  /([A-Za-z0-9_][A-Za-z0-9_.-]*\.(iso|img))(?:$|[?#])/i.exec(url)?.[1] ?? "";

function FetchDialog({
  storages,
  onFetch,
  onClose,
}: {
  storages: string[];
  onFetch: (body: { storage: string; url: string; name: string; sha256: string }) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [url, setUrl] = useState("");
  const [name, setName] = useState<string | null>(null);
  const [sha256, setSha256] = useState("");
  const [storage, setStorage] = useState(storages[0] ?? "");
  const file = name ?? nameIn(url);
  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.fetchImage")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!/^https?:\/\/./.test(url) || !file}
            onClick={() => onFetch({ storage, url: url.trim(), name: file, sha256: sha256.trim() })}
          >
            {t("pve.fetch")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p className="muted">{t("pve.fetchHint")}</p>
      <div className="form">
        <label htmlFor="pve-url">{t("pve.url")}</label>
        <input id="pve-url" type="text" value={url} onChange={(e) => setUrl(e.target.value)} />
        <label htmlFor="pve-url-name">{t("pve.fileName")}</label>
        <input
          id="pve-url-name"
          type="text"
          value={file}
          onChange={(e) => setName(e.target.value)}
        />
        <label htmlFor="pve-url-sum">{t("pve.checksum")}</label>
        <input
          id="pve-url-sum"
          type="text"
          className="mono"
          value={sha256}
          onChange={(e) => setSha256(e.target.value)}
        />
        {storages.length > 1 && (
          <>
            <label htmlFor="pve-url-storage">{t("pve.storage")}</label>
            <select
              id="pve-url-storage"
              value={storage}
              onChange={(e) => setStorage(e.target.value)}
            >
              {storages.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** The files a server keeps for its VMs, disc images first: sent from this computer, or downloaded by the server. */
export function ImagesPanel({ server, node }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const [images, setImages] = useState<PveImage[] | null>(null);
  const [resources, setResources] = useState<PveNode | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [fetching, setFetching] = useState(false);
  const [deleting, setDeleting] = useState<PveImage | null>(null);

  const load = useCallback(
    () => api.pveImages(server.id, node).then(setImages, (err: unknown) => setError(asError(err))),
    [server.id, node],
  );
  const pve = usePve();
  const sent = pve?.sent;
  useEffect(() => void load(), [load, sent]);
  useEffect(() => {
    api.pveNode(server.id, node).then(setResources, () => undefined);
  }, [server.id, node]);

  const storages = (resources?.storages ?? []).filter((s) => s.content.includes("iso"));
  const follow = (name: string, work: ReturnType<typeof api.pveFetchImage>) =>
    work.then(
      (task) =>
        track(
          task,
          t("pve.imageTask", { name }),
          t("pve.imageDone", { name, host: shownName(server) }),
          () => void load(),
        ),
      (err: unknown) => notifyError(t("pve.imageTask", { name }), err),
    );

  return (
    <>
      {error && <ErrorMessage error={error} />}
      <div className="server-buttons">
        <BrowseButton
          kind="file"
          start={null}
          title={t("pve.sendImage")}
          label={t("pve.sendImage")}
          onPick={(path) => pve?.sendFiles(server, [path])}
        />
        {!isEsxiId(server.id) && (
          <button
            type="button"
            className="button"
            disabled={storages.length === 0}
            onClick={() => setFetching(true)}
          >
            {t("pve.fetchImage")}
          </button>
        )}
      </div>
      {resources && storages.length === 0 && <p className="muted">{t("pve.noIsoStorage")}</p>}
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.name")}</th>
            <th>{t("pve.fileKind")}</th>
            <th>{t("pve.storage")}</th>
            <th>{t("pve.size")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {images?.map((image) => (
            <tr key={image.volume}>
              <td>{image.name}</td>
              <td>{t(`pve.content.${image.content}`)}</td>
              <td>{image.storage}</td>
              <td>{formatSize(image.size)}</td>
              <td>
                <button type="button" className="button" onClick={() => setDeleting(image)}>
                  {t("pve.deleteImage")}
                </button>
              </td>
            </tr>
          ))}
          {images?.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                {t("pve.noImages")}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      <p className="muted">{t(isEsxiId(server.id) ? "esxi.dropHint" : "pve.dropHint")}</p>
      {fetching && (
        <FetchDialog
          storages={storages.map((s) => s.name)}
          onFetch={(body) => {
            setFetching(false);
            void follow(body.name, api.pveFetchImage(server.id, node, body));
          }}
          onClose={() => setFetching(false)}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t("pve.deleteImage")}
          confirmLabel={t("pve.deleteImage")}
          onConfirm={() => api.pveDeleteImage(server.id, node, deleting.volume).then(load)}
          onClose={() => setDeleting(null)}
        >
          <p>{t("pve.deleteImageConfirm", { name: deleting.name, host: shownName(server) })}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
