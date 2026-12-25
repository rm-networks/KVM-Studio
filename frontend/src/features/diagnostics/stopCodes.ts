/** The names Microsoft gives to the stop codes seen most in virtual machines. */
export const STOP_CODES: Record<string, string> = {
  "0x0000000a": "IRQL_NOT_LESS_OR_EQUAL",
  "0x0000001a": "MEMORY_MANAGEMENT",
  "0x0000001e": "KMODE_EXCEPTION_NOT_HANDLED",
  "0x00000024": "NTFS_FILE_SYSTEM",
  "0x0000003b": "SYSTEM_SERVICE_EXCEPTION",
  "0x00000050": "PAGE_FAULT_IN_NONPAGED_AREA",
  "0x0000005c": "HAL_INITIALIZATION_FAILED",
  "0x0000005d": "UNSUPPORTED_PROCESSOR",
  "0x0000007a": "KERNEL_DATA_INPAGE_ERROR",
  "0x0000007b": "INACCESSIBLE_BOOT_DEVICE",
  "0x0000007e": "SYSTEM_THREAD_EXCEPTION_NOT_HANDLED",
  "0x0000007f": "UNEXPECTED_KERNEL_MODE_TRAP",
  "0x0000009f": "DRIVER_POWER_STATE_FAILURE",
  "0x000000a5": "ACPI_BIOS_ERROR",
  "0x000000c2": "BAD_POOL_CALLER",
  "0x000000c4": "DRIVER_VERIFIER_DETECTED_VIOLATION",
  "0x000000d1": "DRIVER_IRQL_NOT_LESS_OR_EQUAL",
  "0x000000ef": "CRITICAL_PROCESS_DIED",
  "0x000000f4": "CRITICAL_OBJECT_TERMINATION",
  "0x00000101": "CLOCK_WATCHDOG_TIMEOUT",
  "0x00000109": "CRITICAL_STRUCTURE_CORRUPTION",
  "0x00000116": "VIDEO_TDR_FAILURE",
  "0x00000124": "WHEA_UNCORRECTABLE_ERROR",
  "0x00000133": "DPC_WATCHDOG_VIOLATION",
  "0x00000139": "KERNEL_SECURITY_CHECK_FAILURE",
  "0x00000154": "UNEXPECTED_STORE_EXCEPTION",
  "0xc0000001": "STATUS_UNSUCCESSFUL",
  "0xc000021a": "WINLOGON_FATAL_ERROR",
};

/** What was typed, as in the list: 7b, 0x7B, or the name on the blue screen. */
export function findStopCode(typed: string): string | null {
  const text = typed.trim().toLowerCase();
  if (!text) return null;
  const digits = /^(?:0x)?([0-9a-f]{1,8})$/.exec(text)?.[1];
  if (digits) {
    const code = `0x${digits.padStart(8, "0")}`;
    if (code in STOP_CODES) return code;
  }
  const name = text.replace(/[\s_-]+/g, "_").toUpperCase();
  if (name.length < 4) return null;
  return Object.keys(STOP_CODES).find((code) => STOP_CODES[code]?.includes(name)) ?? null;
}
