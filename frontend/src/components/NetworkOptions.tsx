import { useTranslation } from "react-i18next";

import type { Network } from "../api/client";

/** The networks a card can join: "kvmnet8 (NAT)", "kvmnet0 (Bridged, Ethernet 2)". */
export function NetworkOptions({ networks }: { networks: Network[] }) {
  const { t } = useTranslation();
  const label = (n: Network) => {
    const kind = t(`networks.kind.${n.kind}`, { mode: n.forward_mode ?? "?" });
    return `${n.name} (${n.interface ? `${kind}, ${n.interface}` : kind})`;
  };
  return networks.map((n) => (
    <option key={n.name} value={n.name}>
      {label(n)}
    </option>
  ));
}
