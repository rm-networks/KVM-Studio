import { useState } from "react";
import { useTranslation } from "react-i18next";

import { filePicker, folderPicker } from "../../platform/folders";
import { PathPicker, type PathKind } from "./PathPicker";

interface Props {
  kind: PathKind;
  /** Where the picker opens: the current value, or null. */
  start: string | null;
  title: string;
  onPick: (path: string) => void;
  /** Instead of "Browse…". */
  label?: string;
  disabled?: boolean;
}

/** "Browse…": the window's own dialog, or the backend's listing in a browser. */
export function BrowseButton({ kind, start, title, onPick, label, disabled }: Props) {
  const { t } = useTranslation();
  const [listing, setListing] = useState(false);
  const native = kind === "folder" ? folderPicker() : filePicker(kind);

  return (
    <>
      <button
        type="button"
        className="button"
        disabled={disabled}
        onClick={() => {
          if (native) void native(start).then((path) => path && onPick(path));
          else setListing(true);
        }}
      >
        {label ?? t("files.browse")}
      </button>
      {listing && (
        <PathPicker
          kind={kind}
          title={title}
          start={start}
          onChoose={(path) => {
            setListing(false);
            onPick(path);
          }}
          onClose={() => setListing(false)}
        />
      )}
    </>
  );
}
