import { useTranslation } from "react-i18next";

interface Props {
  running: boolean;
  /** Null where none can arrive. */
  snapshots: boolean | null;
  onSnapshots: (taken: boolean) => void;
}

/** What goes with a VM that moves, and what happens to one that runs. */
export function FollowFields({ running, snapshots, onSnapshots }: Props) {
  const { t } = useTranslation();
  return (
    <>
      {snapshots === null ? (
        <p className="muted">{t("esxi.noSnapshots")}</p>
      ) : (
        <label className="check">
          <input
            type="checkbox"
            checked={snapshots}
            onChange={(e) => onSnapshots(e.target.checked)}
          />
          {t("pve.followSnapshots")}
        </label>
      )}
      {running && <p className="muted">{t("pve.followLive")}</p>}
    </>
  );
}
