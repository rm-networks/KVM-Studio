import {
  type DragEvent,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import type { LabMap, LabMapNic, Network } from "../../api/client";
import {
  BOX,
  boxAt,
  type Cable,
  cableKey,
  cables,
  extent,
  fitting,
  freePort,
  heights,
  networkBox,
  type Places,
  type Point,
  vmBox,
} from "./geometry";
import { type NetworkChoice, PALETTE_TYPE, type Selection, sameSelection } from "./selection";

interface Props {
  map: LabMap;
  places: Places;
  selected: Selection | null;
  onSelect: (selection: Selection | null) => void;
  onMove: (box: string, at: Point) => void;
  onConnect: (uuid: string, network: string) => void;
  onAdd: (kind: NetworkChoice, at: Point) => void;
  onOpen: (selection: Selection) => void;
}

/** What the pointer does: moves a box, or pulls a cable out of one. */
type Drag =
  | { kind: "move"; box: string; from: Point; grab: Point; at: Point; moved: boolean }
  | { kind: "cable"; box: string; at: Point };

const cut = (text: string, most: number) =>
  text.length > most ? `${text.slice(0, most - 1)}…` : text;

/** The networks and the VMs of a lab, moved and joined with the pointer. */
export function LabCanvas(props: Props) {
  const { map, places, selected, onSelect, onMove, onConnect, onAdd, onOpen } = props;
  const { t } = useTranslation();
  const svg = useRef<SVGSVGElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState<{ width: number; height: number } | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<string | null>(null);

  const shown: Places = drag?.kind === "move" ? { ...places, [drag.box]: drag.at } : places;
  const tall = heights(map);
  const height = (id: string) => tall[id] ?? BOX.height;
  // From the places before the drag: the drawing must not change size under the pointer.
  const scale = fitting(extent(places, tall).width, room?.width ?? null);
  const needed = extent(shown, tall);
  const size = {
    width: Math.max(needed.width, (room?.width ?? 0) / scale),
    height: Math.max(needed.height, (room?.height ?? 0) / scale),
  };
  const joined = cables(map, shown);
  const networks = new Map(map.networks.map((n) => [n.name, n]));

  useEffect(() => {
    if (!frame.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => entry && setRoom(entry.contentRect));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const point = (e: { clientX: number; clientY: number }): Point => {
    const drawing = svg.current?.getBoundingClientRect();
    return {
      x: (e.clientX - (drawing?.left ?? 0)) / scale,
      y: (e.clientY - (drawing?.top ?? 0)) / scale,
    };
  };
  const within = (at: Point): Point => ({
    x: Math.max(0, Math.round(at.x)),
    y: Math.max(0, Math.round(at.y)),
  });

  const grab = (box: string, selection: Selection) => (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    onSelect(selection);
    const at = point(e);
    const from = places[box] ?? { x: 0, y: 0 };
    const offset = { x: at.x - from.x, y: at.y - from.y };
    setDrag({ kind: "move", box, from, grab: offset, at: from, moved: false });
    svg.current?.setPointerCapture?.(e.pointerId);
  };
  const pull = (box: string) => (e: ReactPointerEvent) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    setDrag({ kind: "cable", box, at: point(e) });
    svg.current?.setPointerCapture?.(e.pointerId);
  };
  const move = (e: ReactPointerEvent) => {
    if (!drag) return;
    const at = point(e);
    if (drag.kind === "cable") {
      setDrag({ ...drag, at });
      return;
    }
    const to = within({ x: at.x - drag.grab.x, y: at.y - drag.grab.y });
    // A click that trembles is still a click.
    const moved = drag.moved || Math.hypot(to.x - drag.from.x, to.y - drag.from.y) > 3;
    if (moved) setDrag({ ...drag, at: to, moved });
  };
  const drop = (e: ReactPointerEvent) => {
    if (!drag) return;
    setDrag(null);
    if (drag.kind === "move") {
      if (drag.moved) onMove(drag.box, drag.at);
      return;
    }
    const target = boxAt(places, tall, point(e));
    const ends = [drag.box, target ?? ""];
    const vm = ends.find((box) => box.startsWith("v:"));
    const network = ends.find((box) => box.startsWith("n:"));
    if (vm && network) onConnect(vm.slice(2), network.slice(2));
  };

  const keys = (box: string, selection: Selection) => (e: KeyboardEvent) => {
    const step = {
      ArrowLeft: [-10, 0],
      ArrowRight: [10, 0],
      ArrowUp: [0, -10],
      ArrowDown: [0, 10],
    }[e.key];
    const at = places[box];
    if (step && at) {
      e.preventDefault();
      onMove(box, within({ x: at.x + (step[0] ?? 0), y: at.y + (step[1] ?? 0) }));
    } else if (e.key === "Enter") {
      onOpen(selection);
    }
  };

  const paletteOver = (e: DragEvent) => {
    if (e.dataTransfer.types.includes(PALETTE_TYPE)) e.preventDefault();
  };
  const paletteDrop = (e: DragEvent) => {
    const kind = e.dataTransfer.getData(PALETTE_TYPE);
    if (!kind) return;
    e.preventDefault();
    const at = point(e);
    onAdd(kind as NetworkChoice, within({ x: at.x - BOX.width / 2, y: at.y - BOX.height / 2 }));
  };

  const box = (
    id: string,
    selection: Selection,
    look: { className: string; title: string; detail: string; on?: boolean },
  ) => {
    const at = shown[id] ?? { x: 0, y: 0 };
    const chosen = selected !== null && sameSelection(selected, selection);
    const target = drag?.kind === "cable" && drag.box[0] !== id[0];
    return (
      <g
        key={id}
        role="button"
        tabIndex={0}
        aria-label={`${look.title}, ${look.detail}`}
        aria-pressed={chosen}
        className={`lab-box ${look.className}${chosen ? " lab-chosen" : ""}${target ? " lab-target" : ""}`}
        transform={`translate(${at.x} ${at.y})`}
        onPointerDown={grab(id, selection)}
        onDoubleClick={() => onOpen(selection)}
        onFocus={() => !drag && onSelect(selection)}
        onKeyDown={keys(id, selection)}
        onMouseEnter={() => setOver(id)}
        onMouseLeave={() => setOver(null)}
      >
        <title>{`${look.title}, ${look.detail}`}</title>
        <rect width={BOX.width} height={height(id)} rx={3} />
        {look.on !== undefined && (
          <circle className={look.on ? "lab-on" : "lab-off"} cx={14} cy={16} r={4} />
        )}
        <text x={look.on === undefined ? 12 : 25} y={21}>
          {cut(look.title, look.on === undefined ? 23 : 21)}
        </text>
        <text x={12} y={39} className="lab-detail">
          {cut(look.detail, 28)}
        </text>
        <circle
          className="lab-port"
          cx={BOX.width / 2}
          cy={height(id)}
          r={5}
          onPointerDown={pull(id)}
        >
          <title>{t("labs.pull")}</title>
        </circle>
      </g>
    );
  };

  const cable = (vm: LabMap["vms"][number], nic: LabMapNic, { path, middle }: Cable) => {
    const network = networks.get(nic.network ?? "");
    if (!network) return null;
    const selection: Selection = { kind: "nic", uuid: vm.uuid, mac: nic.mac };
    const chosen = selected !== null && sameSelection(selected, selection);
    const near = over === null || over === vmBox(vm.uuid) || over === networkBox(network.name);
    const label = [
      nic.vlans.length > 1
        ? t("labs.trunk", { vlans: nic.vlans.join(", ") })
        : nic.vlans.length === 1
          ? t("labs.vlan", { vlan: nic.vlans[0] })
          : "",
      nic.reserved || nic.address,
    ].filter(Boolean);
    return (
      <g
        key={`${vm.uuid}-${nic.mac}`}
        className={`lab-cable${chosen ? " lab-chosen" : ""}${near ? "" : " lab-faded"}${
          nic.connected && network.active ? "" : " lab-cut"
        }`}
      >
        <path className="lab-line" d={path} />
        <path
          className="lab-grip"
          d={path}
          role="button"
          tabIndex={0}
          aria-label={`${vm.name}, ${network.name}, ${nic.mac}`}
          onPointerDown={(e) => {
            e.stopPropagation();
            onSelect(selection);
          }}
          onFocus={() => onSelect(selection)}
        >
          <title>{[`${vm.name}, ${network.name}`, nic.mac, ...label].join("\n")}</title>
        </path>
        {label.length > 0 && (
          <text x={middle.x} y={middle.y - 5} textAnchor="middle" className="lab-label">
            {label.join(", ")}
          </text>
        )}
      </g>
    );
  };

  const detailOf = (n: Network) => {
    const kind =
      n.kind === "other"
        ? t("networks.kind.other", { mode: n.forward_mode ?? "?" })
        : n.kind === "host_only" && !n.host_ip
          ? t("labs.kind.isolated")
          : t(`networks.kind.${n.kind}`);
    const where = n.kind === "bridged" ? n.interface : n.subnet;
    return [n.active ? null : t("networks.stopped"), kind, where].filter(Boolean).join(", ");
  };
  const pulledBox = drag?.kind === "cable" ? places[drag.box] : undefined;
  const pulled = drag && pulledBox && freePort(pulledBox, height(drag.box));

  return (
    <div ref={frame} className="list lab-frame" onDragOver={paletteOver} onDrop={paletteDrop}>
      <svg
        ref={svg}
        width={size.width * scale}
        height={size.height * scale}
        viewBox={`0 0 ${size.width} ${size.height}`}
        role="group"
        aria-label={t("labs.title")}
        onPointerDown={(e) => e.target === e.currentTarget && onSelect(null)}
        onPointerMove={move}
        onPointerUp={drop}
        onPointerCancel={() => setDrag(null)}
      >
        {map.vms.flatMap((vm) =>
          vm.nics.map((nic) => {
            const drawn = joined.get(cableKey(vm.uuid, nic.mac));
            return drawn ? cable(vm, nic, drawn) : null;
          }),
        )}
        {pulled && drag?.kind === "cable" && (
          <line className="lab-pulled" x1={pulled.x} y1={pulled.y} x2={drag.at.x} y2={drag.at.y} />
        )}
        {map.networks.map((n) =>
          box(
            networkBox(n.name),
            { kind: "network", name: n.name },
            {
              className: `lab-network${n.active ? "" : " lab-stopped"}`,
              title: n.name,
              detail: detailOf(n),
            },
          ),
        )}
        {map.vms.map((vm) =>
          box(
            vmBox(vm.uuid),
            { kind: "vm", uuid: vm.uuid },
            {
              className: "lab-vm",
              title: vm.name,
              detail: t(`state.${vm.state}`),
              on: vm.state === "running",
            },
          ),
        )}
        {/* Over the boxes, to be seen whole. */}
        {[...joined].map(([key, { from, to }]) => (
          <g key={key} className="lab-plug">
            <circle cx={from.x} cy={from.y} r={4} />
            <circle cx={to.x} cy={to.y} r={4} />
          </g>
        ))}
      </svg>
    </div>
  );
}
