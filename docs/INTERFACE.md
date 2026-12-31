# Interface

The layout follows that of a classic desktop virtualization application, with
a style of its own: a sober and dense desktop application, light or dark theme,
Breeze icons.

## Look

- Neutral grey window, white views (lists, fields, pages), 1 px borders, a
  single corner radius, no gradients, glows or decorative shadows.
- One accent colour, taken from the logo, for the main button, the selection
  and the focus.
- The system font; one spacing scale (4, 8, 12, 16 px); one icon size,
  16 px, the one Breeze draws them for.
- Text keeps a contrast of at least 4.5:1 in both themes, on main and disabled
  buttons too; a test checks every colour pair.
- One main button in each view. Drop-down lists look like the other fields and open
  with the keyboard: arrows, first letters, Enter, Escape.
- A selected row is coloured whole, in one tint, and its text wraps rather
  than being cut.
- Bars that run out of room keep their first items and move the others to a
  "»" menu (tabs).
- Only what works is shown: a feature still to come has no menu entry, button
  or setting.

## Assistants

New virtual machine, first run, uninstall and cloning share one frame: a header
with the logo, the title of the page and a discreet "Step 2 of 7" with a thin
progress bar; the page; a fixed footer with Cancel, Back and Next aligned to the
right, Next being the main button. The uninstall assistant is alone in its own
window.

## Main window

- Menus: File, Edit, View, VM, Tabs, Tools, Help. Tools holds the Network Lab Designer, the
  Lab Library, Scripts and Plugins.
- Toolbar under the menus. Send Key lists the combinations of Preferences >
  Hotkeys; the full screen bar has the same list.
- On Windows, a console that has the keyboard also gets F10, Shift+F10, Alt+F4 and
  Alt+Space. Alt+Tab, Ctrl+Esc and the Windows key stay with Windows: use Send Key.
- Library tree on the left (folders and VMs), then the servers and the other
  computers, with their VMs. A disconnected one asks for its password when it
  is opened. A VM dropped on a server is copied there; a VM of a
  server dropped on a folder is copied here. A dialog confirms first.
- Ctrl+click selects several VMs, here and on servers. The right click is then
  about all of them.
- A server has its own tab: Summary, Storage, Networks, Files, Backups, Access, Tasks, Log and
  Shell, without what it does not have. Files dropped on it or on its name in the
  library, or pasted there, are sent to it: a dialog asks for the storage.
- A VM of another KVM Studio dropped on a folder is copied here; a VM of this
  computer dropped on another computer is copied there.
- Home: new VM, connect to a server, and the CPU, memory and disk of
  this computer (green, orange from 80 %, red above 95 %), its cores and threads
  (`8C/16T`; only the threads when the cores are not known) and the traffic of its
  network cards; not for a guest.
- Tabs in the middle: Home, then one tab per open VM. Their bar is hidden until
  Preferences > Interface shows it; a VM is opened from the library or the Tabs
  menu, and My Computer goes back to Home. The Network Lab Designer is a tab too, and
  shows the bar while it is open.
- Status bar at the bottom: the connection of the active tab (this computer, a Proxmox VE
  or ESXi server, another KVM Studio), its versions and its number of VMs, then the
  task under way with a Cancel button. From two tasks on, their overall progress: a click
  opens the list, where each is cancelled, or all.
- The snapshot buttons of the toolbar work on the VMs of servers too. Without a snapshot to go
  back to, the second one says so.
- A running VM with a serial console shows Screen and Serial Console views
  above its console; the console shows how many people are on it when the
  VMs are shared on the local network. While two people or more are on it,
  the mention "Guest resolution kept, scaled locally" follows, and View >
  Autofit Guest is greyed out with "Off while the console is shared".

A guest of LAN sharing has no Edit menu (Preferences, virtual network editor)
and no first-run assistant; File > Log Out ends the session.

The VM menu and the right click on a VM of the library show the same list.
The right click on a library folder has Open Folder, which opens the
folder in the file manager of the desktop (owner only). Help > Documentation
opens the project page in the default browser. When the running VMs hold more
host memory than the limit of Preferences > Memory, a notice says so once.

Servers and other computers of the library can be put in folders, by drag and drop or
with Move to Folder in their menu (owner only). Dropped above or below another server, a
server takes that place. Copies that were cut are offered again on
Home.

Help > Activity (owner only) shows the operations under way and the log of what was
done. Closing its window stops nothing.

Help > Tutorials lists short tutorials. Each is a line at the top of the window it is about:
it outlines what it talks about and goes on when the step is done. A window shows its own the
first time it is opened, unless Preferences > Interface says otherwise. Help > Diagnostics
and Check for Updates are owner only.

At its start, the application checks in the background what it needs and whether a newer
version exists. Nothing waits for it. A notice says what is missing, and a window
proposes the new version, until it is installed or skipped.

A running VM of a Proxmox VE or ESXi server has Copy Files and Install Guest Tools in
its menu, and Copy Text on ESXi.

The menu entries are detailed in section 5 of the
[specifications](SPECIFICATIONS.md).

## Dialogs

- VM settings (Hardware and Options tabs).
- New VM assistant.
- Easy Install, for a system that installs itself (owner only).
- Snapshot manager.
- Virtual network editor.
- Preferences: Workspace, ISO Libraries, Virtual Machines, Interface,
  Display, Hotkeys, Memory, Advanced.
- ISO picker.
- Login (shared web mode).
- First-run assistant.

Every destructive action asks for a confirmation. libvirt errors are shown in
plain words, with the raw message available on demand.

## Shortcuts

Shortcuts follow the usual conventions of desktop virtualization software and
can be remapped. In web mode, the browser takes Ctrl+W, Ctrl+N and Ctrl+T:
other combinations must then be assigned to them. Window mode has no such
limit.

## Languages

English and French, with i18next. English is the default; French is picked
in Preferences, or on the first page of the first-run assistant, and applies
at once. The language of the desktop is not looked at. A guest of LAN
sharing picks theirs in Edit > Language, kept by their own browser.
