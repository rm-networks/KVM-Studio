import * as RadixDialog from "@radix-ui/react-dialog";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { X } from "../icons";
import { Tutorial } from "../features/tutorials/Tutorial";
import type { TutorialId } from "../features/tutorials/tutorials";
import "./Dialog.css";
import { focusFirstField, staysOpen } from "./focus";
import { useWindowFrame } from "./useWindowFrame";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: ReactNode;
  /** Right of the footer: OK, Cancel, Apply. None: no footer. */
  buttons?: ReactNode;
  /** Left of the footer, for actions that do not close the dialog. */
  extraButtons?: ReactNode;
  width?: number;
  /** Without it, as high as what it holds. */
  height?: number;
  /** The tutorial of this window, when it has one. */
  tutorial?: TutorialId;
}

export function Dialog({
  open,
  onOpenChange,
  title,
  children,
  buttons,
  extraButtons,
  width = 440,
  height,
  tutorial,
}: Props) {
  const { t } = useTranslation();
  const frame = useWindowFrame(width, { open, height });
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="dialog-overlay" />
        <RadixDialog.Content
          className="dialog"
          style={frame.style}
          aria-describedby={undefined}
          onPointerDownOutside={staysOpen}
          onOpenAutoFocus={(e) =>
            focusFirstField(e, ".dialog-body", ".dialog-buttons .button-primary")
          }
        >
          <div className="dialog-titlebar" onPointerDown={frame.onPointerDown}>
            {/* The title is often the label that opened it: "Add Network…". */}
            <RadixDialog.Title className="dialog-title">
              {title.replace(/…$/, "")}
            </RadixDialog.Title>
            <RadixDialog.Close className="icon-button" aria-label={t("about.close")}>
              <X />
            </RadixDialog.Close>
          </div>
          {tutorial && <Tutorial id={tutorial} />}
          <div className="dialog-body">{children}</div>
          {buttons && (
            <div className="dialog-buttons">
              {extraButtons && <div className="dialog-buttons-start">{extraButtons}</div>}
              {buttons}
            </div>
          )}
          {frame.handles}
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
