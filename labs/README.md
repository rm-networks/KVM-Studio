# Lab library

The labs listed in **Tools > Lab Library**. Each file holds the networks, the
virtual machines and the scripts of a lab, and no system: each person gives
their own installation images when they import it.

## Share yours

1. Build the lab in KVM Studio, its machines in one folder of the library.
2. In **Tools > Network Lab Designer**, choose the folder, then **Export**. The
   file has no address of a card, no note and no password of yours.
3. Fill in what only you know (see below), in a text editor.
4. Try it: **Import** the file, and follow your own description to the end.
5. Add the file to this folder under a short name in lower case
   (`mail-server.json`), run `python labs/index.py`, and open a pull request.

`labs/index.py` checks every file and writes `index.json`, the list the
interface reads. The same check runs on every pull request.

## What to fill in

| Field | What it is for |
| --- | --- |
| `title`, `summary` | What the list shows: one line each. |
| `description` | What the lab is, then the steps in order. Plain text. |
| `author` | The name to show. |
| `fr` | The same `title`, `summary` and `description` in French. |
| `role` of a machine | One or two sentences; they become its notes. |
| `image` of a machine | The `https` page where its installation image is found. |
| `rank`, `pause` of a machine | The start order, and the seconds left before the next rank. |
| `address` of a card | Kept for it by the DHCP server of the network. |
| `vlans` of a card | `[10]`: in VLAN 10. `[10, 20]`: carries both, tagged. The network needs `"vlans": true`. |
| `scripts` | `name`, `description`, `language` (`sh`, `bash`, `python`, `powershell` or `cmd`), `body`, and `timeout` in seconds. |

`profile` is one of `windows11`, `windows10`, `windows-server`, `linux`,
`firewall`, `nested` or `other`.

## Rules

- No password, key or licence in the file. A script asks for what it needs as
  an argument.
- Scripts download from the site of the software itself, over HTTPS, and check
  the signature of packages when there is one.
- Use private subnets that few people have at home: not `192.168.0.0/24` nor
  `192.168.1.0/24`.
- Attack tools stay inside the lab, and the description says so.
- By sharing a lab, you put it under the [MIT licence](../LICENSE) of the
  project.
