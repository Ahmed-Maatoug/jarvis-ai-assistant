# scripts/install.ps1 — bootstrap Jarvis on Windows 11.
# Run from repo root: powershell -ExecutionPolicy Bypass -File scripts\install.ps1
#
# Idempotent: safe to re-run. Only fetches what's missing.

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

function Say($msg, $color = "Gray") { Write-Host $msg -ForegroundColor $color }

Say ""
Say "=== Jarvis bootstrap ===" Cyan
Say "Repo: $repo"

# --- 1. uv (manages Python 3.12 for us; no system Python install needed) ---
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Say "[*] Installing uv..." Yellow
    winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements
    $env:PATH = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe;$env:PATH"
} else {
    Say "[ok] uv present"
}

Say "[*] Ensuring Python 3.12 (ML wheels lag on 3.13)..." Yellow
uv python install 3.12

# --- 2. Python workspace ---
Say ""
Say "[*] Syncing Python workspace..." Yellow
Push-Location $repo
try {
    uv sync --package jarvis-core --package jarvis-shared --package mcp-pc-control
    uv sync --package jarvis-voice   # heavier: whisper, wake word, TTS
} finally { Pop-Location }

# --- 3. Claude CLI — Jarvis runs on your Pro/Max subscription, not an API key ---
Say ""
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Say "[*] Installing Claude CLI..." Yellow
    npm install -g @anthropic-ai/claude-code
} else {
    Say "[ok] claude CLI present ($(claude --version))"
}
Say "[!] If you have never signed in, run 'claude' once and complete login." Yellow
Say "    A Pro/Max subscription is enough - no ANTHROPIC_API_KEY needed." DarkGray

# --- 4. Wake word model ---
$wake = Join-Path $repo "config\wakewords\hey_jarvis.onnx"
if (-not (Test-Path $wake)) {
    Say ""
    Say "[*] Downloading openWakeWord 'hey_jarvis'..." Yellow
    $url = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/hey_jarvis_v0.1.onnx"
    try {
        Invoke-WebRequest -Uri $url -OutFile $wake -UseBasicParsing
        Say "[ok] $wake"
    } catch {
        Say "[warn] Wake model download failed - push-to-talk still works." Yellow
    }
} else { Say "[ok] wake model present" }

# --- 5. Piper fallback voice (edge-tts is the default and needs no download) ---
$voice = Join-Path $repo "config\voices\en_US-lessac-medium.onnx"
if (-not (Test-Path $voice)) {
    Say "[*] Downloading Piper offline fallback voice..." Yellow
    $base = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium"
    try {
        Invoke-WebRequest -Uri "$base/en_US-lessac-medium.onnx" -OutFile $voice -UseBasicParsing
        Invoke-WebRequest -Uri "$base/en_US-lessac-medium.onnx.json" -OutFile "$voice.json" -UseBasicParsing
        Say "[ok] $voice"
    } catch {
        Say "[warn] Piper voice download failed - edge-tts is the default anyway." Yellow
    }
} else { Say "[ok] piper voice present" }

# --- 6. .env ---
$envFile = Join-Path $repo ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $repo ".env.example") $envFile
    (Get-Content $envFile) -replace '^ANTHROPIC_API_KEY=.*$', 'ANTHROPIC_API_KEY=' |
        Set-Content $envFile -Encoding utf8
    Say "[ok] created .env (API key intentionally blank - subscription auth is used)"
}

# --- 7. PWA console ---
Say ""
if (Get-Command pnpm -ErrorAction SilentlyContinue) {
    Say "[*] Installing PWA dependencies..." Yellow
    Push-Location (Join-Path $repo "apps\pwa")
    try { pnpm install } finally { Pop-Location }
} else {
    Say "[warn] pnpm not found - skipping console. Install: npm i -g pnpm" Yellow
}

# --- 8. GPU check for Whisper ---
Say ""
Say "[*] Testing GPU for faster-whisper..." Yellow
Push-Location $repo
try {
    $probe = uv run --active python -c "from faster_whisper import WhisperModel; WhisperModel('distil-small.en', device='cuda', compute_type='int8_float16'); print('GPU OK')" 2>&1
    if ($LASTEXITCODE -eq 0) { Say "[ok] $probe" Green }
    else { Say "[warn] GPU init failed - Whisper will use CPU." Yellow }
} catch {
    Say "[warn] GPU probe failed - Whisper will use CPU." Yellow
} finally { Pop-Location }

Say ""
Say "=== Done ===" Green
Say "Next:" Cyan
Say "  1. claude                                                    # sign in, once"
Say "  2. uv run --active --package jarvis-core jarvis-cli          # text console"
Say "  3. uv run --active --package jarvis-voice python -m jarvis_voice.main --say ""All systems online."""
Say "  4. cd apps\pwa; pnpm dev                                     # holographic console"
Say "  5. uv run --active --with honcho honcho start                # everything"
