import { Plus, Server } from "lucide-react";
import { useTranslation } from "react-i18next";

import { APP_NAME } from "../../brand";
import { CutCopies } from "./CutCopies";
import { HostUsage } from "./HostUsage";
import "./HomeTab.css";

interface Props {
  onNewVm: () => void;
  onConnect?: () => void;
  /** Home is in sight and its reader manages the host: its resources are read. */
  showUsage: boolean;
  /** Its reader is the owner of the host, not a guest of the LAN. */
  manages?: boolean;
}

export function HomeTab({ onNewVm, onConnect, showUsage, manages = false }: Props) {
  const { t } = useTranslation();
  return (
    <div className="home">
      <img className="home-logo" src="/logo.png" alt="" width={64} height={64} />
      <h1 className="home-title">{APP_NAME}</h1>
      <button type="button" className="button home-action" onClick={onNewVm}>
        <Plus aria-hidden />
        {t("home.create")}
      </button>
      {onConnect && (
        <button type="button" className="button home-action" onClick={onConnect}>
          <Server aria-hidden />
          {t("home.connect")}
        </button>
      )}
      {manages && <CutCopies />}
      {showUsage && <HostUsage />}
    </div>
  );
}
