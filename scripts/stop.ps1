# Stop every Jarvis process, including the ones honcho leaves behind.
#
# honcho on Windows does not reap its process tree: killing the supervisor
# leaves core, voice, hotkey, the Discord bot and all twenty-two MCP servers
# running. Start it again and you get a second full set. Two Discord bots both
# answer, two voice loops both speak, and two copies of Whisper fill a 6GB card
# until transcription stalls — all of which look like separate bugs.
#
# Run this before `honcho start`, every time.

$ErrorActionPreference = "SilentlyContinue"

$patterns = @(
    "jarvis_core.main",
    "jarvis_voice.main",
    "jarvis_hotkey.main",
    "jarvis_discord.bot",
    "mcp_*.server",
    "honcho"
)

$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'"
$targets = $procs | Where-Object {
    $cmd = $_.CommandLine
    if (-not $cmd) { return $false }
    if ($cmd -notlike "*jarvis*") { return $false }
    foreach ($p in $patterns) { if ($cmd -like "*$p*") { return $true } }
    return $false
}

if (-not $targets) {
    Write-Host "Nothing running."
    exit 0
}

Write-Host "Stopping $($targets.Count) Jarvis process(es)..."
foreach ($t in $targets) {
    try { Stop-Process -Id $t.ProcessId -Force -ErrorAction Stop } catch {}
}

Start-Sleep -Seconds 3

$left = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
    $_.CommandLine -like "*jarvis*"
}
if ($left) {
    Write-Host "Still running: $($left.Count). Trying once more..."
    foreach ($t in $left) { try { Stop-Process -Id $t.ProcessId -Force } catch {} }
    Start-Sleep -Seconds 2
}

$final = (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
    $_.CommandLine -like "*jarvis*"
}).Count
Write-Host "Jarvis processes remaining: $final"
