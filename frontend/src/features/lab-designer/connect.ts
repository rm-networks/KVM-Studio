import { api, type LabMapVm } from "../../api/client";

/** A new card, of the model the VM already has: its system knows it. */
export const connect = (vm: LabMapVm, network: string) =>
  api.addNic(vm.uuid, network, vm.nics[0]?.model || "virtio");
