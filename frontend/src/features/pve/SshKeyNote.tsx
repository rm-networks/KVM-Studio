import { ShieldAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { UnknownKey } from "./sshKey";

/** Shows the SSH key of a server never seen, or not the same any more. */
export function SshKeyNote({ unknown }: { unknown: UnknownKey }) {
  const { t } = useTranslation();
  return (
    <>
      <div className={unknown.changed ? "note note-error" : "note note-warn"} role="alert">
        <ShieldAlert aria-hidden />
        <span>
          {t(unknown.changed ? "pve.sshChanged" : "pve.sshUnknown", { host: unknown.host })}
        </span>
      </div>
      <p className="mono">{unknown.fingerprint}</p>
      <p className="muted">{t("pve.sshHint")}</p>
    </>
  );
}
