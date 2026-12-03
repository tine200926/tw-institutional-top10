# Trigger GitHub Actions workflow tw-insti-daily.yml if today's data is not yet published.
$ErrorActionPreference = "Stop"

$Repo = "tine200926/tw-institutional-top10"
$Workflow = "tw-insti-daily.yml"
$LogDir = Join-Path $PSScriptRoot "..\logs"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$LogFile = Join-Path $LogDir "scheduler.log"

function Write-Log([string]$Message) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "$ts $Message" | Add-Content -Path $LogFile -Encoding UTF8
}

$today = (Get-Date).ToString("yyyy-MM-dd")

try {
    # Check latest_date from GitHub main branch to avoid redundant runs if 16:20 already updated
    $rawIndex = & gh api "repos/$Repo/contents/docs/data/index.json" --jq ".content" 2>$null
    if ($LASTEXITCODE -eq 0 -and $rawIndex) {
        $jsonText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String(($rawIndex -replace "\s", "")))
        $indexObj = $jsonText | ConvertFrom-Json
        if ($indexObj.latest_date -eq $today) {
            Write-Log "SKIP: $today is already published on main."
            exit 0
        }
    }
}
catch {
    Write-Log "WARN: Failed to check latest_date ($($_.Exception.Message)); proceeding to trigger."
}

try {
    $out = & gh workflow run $Workflow -R $Repo -f days=25 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Log "TRIGGERED: $Workflow for $today. $out"
    }
    else {
        Write-Log "ERROR: gh workflow run exited $LASTEXITCODE. $out"
        exit $LASTEXITCODE
    }
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}
