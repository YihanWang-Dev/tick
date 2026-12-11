# Windows source desktop launcher (PowerShell 5.1+).
# Usage: .\start-desktop.ps1 [-Rebuild]
# No persistent execution-policy changes. Close dev.ps1 before using this launcher.
[CmdletBinding()]
param([switch]$Rebuild)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$FrontendDir = Join-Path $Root 'frontend'
$BackendDir = Join-Path $Root 'backend'
$IndexFile = Join-Path $FrontendDir 'dist\index.html'

try {
    if ($env:OS -ne 'Windows_NT') { throw 'This launcher requires Windows.' }
    if (-not (Test-Path -LiteralPath (Join-Path $BackendDir 'app\desktop.py') -PathType Leaf)) {
        throw 'Desktop entry point not found. Keep this script in the repository root.'
    }
    $Uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $Uv) { throw 'uv not found. Install uv, then reopen PowerShell.' }

    if ($Rebuild -or -not (Test-Path -LiteralPath $IndexFile -PathType Leaf)) {
        $Pnpm = Get-Command pnpm -ErrorAction SilentlyContinue
        if (-not $Pnpm) { throw 'pnpm not found. Install Node.js 20+ and pnpm, then reopen PowerShell.' }
        Push-Location -LiteralPath $FrontendDir
        try {
            Write-Host '[desktop] Installing frontend dependencies...'
            & $Pnpm.Source install --frozen-lockfile
            if ($LASTEXITCODE -ne 0) { throw "pnpm install failed (exit $LASTEXITCODE)." }
            # esbuild stages temp files under %TEMP%; if security software or a cleaner locks
            # that folder the delete fails with "Access is denied". Build in-repo and retry once.
            $BuildTemp = Join-Path $FrontendDir 'node_modules\.cache\tsp-build-temp'
            New-Item -ItemType Directory -Force -Path $BuildTemp | Out-Null
            $PreviousTmp = $env:TMP
            $PreviousTemp = $env:TEMP
            $env:TMP = $BuildTemp
            $env:TEMP = $BuildTemp
            try {
                $built = $false
                for ($attempt = 1; $attempt -le 2 -and -not $built; $attempt++) {
                    if ($attempt -eq 2) {
                        Write-Host '[desktop] Build failed, retrying once...' -ForegroundColor Yellow
                    } else {
                        Write-Host '[desktop] Building frontend...'
                    }
                    & $Pnpm.Source build
                    $built = $LASTEXITCODE -eq 0
                }
                if (-not $built) { throw "pnpm build failed (exit $LASTEXITCODE)." }
            } finally {
                $env:TMP = $PreviousTmp
                $env:TEMP = $PreviousTemp
            }
        } finally { Pop-Location }
        if (-not (Test-Path -LiteralPath $IndexFile -PathType Leaf)) {
            throw 'Frontend build did not produce frontend\dist\index.html.'
        }
    }

    Push-Location -LiteralPath $BackendDir
    try {
        Write-Host '[desktop] Syncing Python desktop dependencies...'
        & $Uv.Source sync --frozen --extra desktop
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed (exit $LASTEXITCODE)." }

        # .NET Framework refuses to load assemblies from a folder Windows classifies as
        # Internet zone, and such a folder marks newly created children too; clr-loader
        # then reports "Failed to resolve Python.Runtime.Loader.Initialize". A venv created
        # outside the repository is not affected, so use it when this check fails.
        # stderr is discarded: with ErrorActionPreference Stop a redirected native
        # stderr record would terminate the script instead of returning an exit code.
        $TestClr = {
            $ErrorActionPreference = 'Continue'
            & $Uv.Source run --no-sync python -c 'import clr' *> $null
            $LASTEXITCODE
        }
        if ((& $TestClr) -ne 0) {
            $FallbackRoot = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:USERPROFILE }
            $FallbackVenv = Join-Path $FallbackRoot 'tick-desktop\venv'
            Write-Host "[desktop] This folder blocks .NET assembly loading; using $FallbackVenv instead." -ForegroundColor Yellow
            $env:UV_PROJECT_ENVIRONMENT = $FallbackVenv
            & $Uv.Source sync --frozen --extra desktop
            if ($LASTEXITCODE -ne 0) { throw "uv sync failed for $FallbackVenv (exit $LASTEXITCODE)." }
            if ((& $TestClr) -ne 0) {
                throw 'Python cannot load the .NET runtime. Allow this project in your security software, or move the repository folder.'
            }
        }

        Write-Host '[desktop] Opening TSP. Close the desktop window to exit.'
        # --no-sync preserves the desktop dependencies installed above.
        & $Uv.Source run --no-sync python -m app.desktop
        if ($LASTEXITCODE -ne 0) { throw "Desktop exited with code $LASTEXITCODE. Check data\logs\desktop.log." }
    } finally { Pop-Location }
} catch {
    Write-Host "[desktop] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
