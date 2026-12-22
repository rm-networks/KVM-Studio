import { Plus } from "lucide-react";
import { useTranslation } from "react-i18next";

import { APP_NAME } from "../../brand";
import { HostUsage } from "./HostUsage";
import "./HomeTab.css";

interface Props {
  onNewVm: () => void;
  /** Home is in sight and its reader manages the host: its resources are read. */
  showUsage: boolean;
}

export function HomeTab({ onNewVm, showUsage }: Props) {
  const { t } = useTranslation();
  return (
    <div className="home">
      <img className="home-logo" src="/logo.png" alt="" width={64} height={64} />
      <h1 className="home-title">{APP_NAME}</h1>
      <button type="button" className="button home-action" onClick={onNewVm}>
        <Plus aria-hidden />
        {t("home.create")}
      </button>
      {showUsage && <HostUsage />}
    </div>
  );
}
