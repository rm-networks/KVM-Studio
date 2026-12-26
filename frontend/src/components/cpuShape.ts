/** vcpus counts every thread, as the hypervisor and the system in the VM do. */
export interface CpuShape {
  vcpus: number;
  threads: number;
}

export const isValidCpu = ({ vcpus, threads }: CpuShape) => vcpus >= 1 && vcpus % threads === 0;
