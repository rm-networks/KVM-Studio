import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type CopyFacts } from "../../api/client";
import { formatSize } from "../../i18n/units";
import type { CopySource } from "./pveContext";

interface Props {
  sources: CopySource[];
  /** Where the disks go on a server: its name, and the bytes free there. */
  there?: { name: string; free: number };
  /** The folder of an export; the one of the virtual machines otherwise. */
  folder?: string;
  /** Whether the disks are written on this computer, even on their way. */
  here?: boolean;
  /** A backup, which holds the TPM. */
  whole?: boolean;
}

const factsOf = (source: CopySource, folder?: string) =>
  "remote" in source
    ? api.pveCopyFacts(source.remote.server.id, source.remote.vm.vmid)
    : api.copyFacts(source.local.uuid, folder);

/** Said before a copy or an export: the TPM that stays behind, the room that may be missing. */
export function CopyNotes({ sources, there, folder, here = true, whole = false }: Props) {
  const { t } = useTranslation();
  const [found, setFound] = useState<CopyFacts[]>([]);
  // The same virtual machines, whatever list they come in.
  const [asked] = useState(sources);

  useEffect(() => {
    let gone = false;
    // The copy itself says what cannot be read.
    Promise.all(asked.map((source) => factsOf(source, folder))).then(
      (facts) => !gone && setFound(facts),
      () => !gone && setFound([]),
    );
    return () => {
      gone = true;
    };
  }, [asked, folder]);

  const needed = found.reduce((sum, facts) => sum + facts.needed, 0);
  const free = found[0]?.free ?? null;
  const size = formatSize(needed);
  return (
    <>
      {here && free !== null && needed > free && (
        <div className="note note-warn">
          <span>{t("copyNotes.roomHere", { needed: size, free: formatSize(free) })}</span>
        </div>
      )}
      {there && needed > there.free && (
        <div className="note note-warn">
          <span>
            {t("copyNotes.roomThere", {
              needed: size,
              free: formatSize(there.free),
              name: there.name,
            })}
          </span>
        </div>
      )}
      {!whole && found.some((facts) => facts.tpm) && (
        <div className="note note-warn">
          <span>{t("copyNotes.tpm")}</span>
        </div>
      )}
    </>
  );
}
