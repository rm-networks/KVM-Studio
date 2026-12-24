# Install the Windows version silently, use it, remove it.
$ErrorActionPreference = "Stop"
$setup = (Get-ChildItem dist\*-setup.exe).FullName
$app = "$env:ProgramFiles\KVM Studio"

function Run($program, $arguments) {
    $process = Start-Process $program -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "$program ended with $($process.ExitCode)" }
}

# /TASKS= leaves the hypervisor of Windows as it is: turning it on needs a restart.
Run $setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=", "/LOG=$env:RUNNER_TEMP\setup.log"
& "$app\kvm-studio.cmd" --version
if ($LASTEXITCODE) { throw "the application does not run" }
& "$app\kvm-studio.cmd" --check
(Get-CimInstance Win32_Processor)[0].Name  # some faults are those of one processor
& "$app\python\python.exe" .github\scripts\windows-smoke.py
if ($LASTEXITCODE) { throw "the application does not work" }

# Installing again over itself is an update.
Run $setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS="
& "$app\kvm-studio.cmd" --version

Run "$app\unins000.exe" "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
Start-Sleep 5  # the uninstaller goes on from a copy of itself
if (Test-Path $app) { throw "left behind: $(Get-ChildItem -Recurse $app | Select-Object -First 10)" }
exit 0
