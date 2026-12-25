import type { ScriptContent } from "../../api/client";

/** Starting points: they read, except the updates, which say so in their name. */
export const EXAMPLES: Record<string, Pick<ScriptContent, "language" | "body" | "timeout">> = {
  summaryLinux: {
    language: "sh",
    timeout: 60,
    body: `# Name, system, addresses, memory and free space
hostname
. /etc/os-release && echo "$PRETTY_NAME, $(uname -r)"
uptime
ip -brief address 2>/dev/null
free -m 2>/dev/null
df -h -x tmpfs -x devtmpfs
`,
  },
  updatesLinux: {
    language: "sh",
    timeout: 3600,
    body: `# Installs the updates of the system, whatever its package manager
set -e
if command -v apt-get >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get -y upgrade
elif command -v dnf >/dev/null; then
  dnf -y upgrade
elif command -v zypper >/dev/null; then
  zypper --non-interactive update
elif command -v pacman >/dev/null; then
  pacman -Syu --noconfirm
else
  echo "No known package manager" >&2
  exit 1
fi
[ -f /var/run/reboot-required ] && echo "A restart is needed" || true
`,
  },
  summaryWindows: {
    language: "powershell",
    timeout: 120,
    body: `# Name, version, addresses, memory and free space
$os = Get-CimInstance Win32_OperatingSystem
"$env:COMPUTERNAME: $($os.Caption) $($os.Version)"
"Started: $($os.LastBootUpTime)"
"Free memory: {0:n0} MB of {1:n0} MB" -f ($os.FreePhysicalMemory / 1kb), ($os.TotalVisibleMemorySize / 1kb)
Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -ne '127.0.0.1' |
  Format-Table InterfaceAlias, IPAddress, PrefixLength -AutoSize
Get-Volume | Where-Object DriveLetter |
  Format-Table DriveLetter, FileSystemLabel, SizeRemaining, Size -AutoSize
`,
  },
  servicesWindows: {
    language: "powershell",
    timeout: 120,
    body: `# Services that start with Windows and are stopped
Get-CimInstance Win32_Service -Filter "StartMode='Auto' AND State<>'Running'" |
  Format-Table Name, DisplayName, ExitCode -AutoSize
`,
  },
};
