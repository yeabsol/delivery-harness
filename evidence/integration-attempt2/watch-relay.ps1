$names = @('trp2-week2-harness-1', 'trp2-week2-interim-run3-harness-1', 'trp2-larkspur-a1')
$since = '2026-12-19T01:44:00Z'
$receipt = Join-Path $PSScriptRoot 'relay-recovery.txt'

while (-not (Test-Path -LiteralPath $receipt)) {
    foreach ($name in $names) {
        $entry = docker logs --timestamps --since $since $name 2>&1 |
            Where-Object { $_.ToString() -match '^\S+.*\brelay connected\b' } |
            Select-Object -First 1
        if (-not $entry) { continue }

        $timestamp = ($entry.ToString() -split '\s+', 2)[0]
        Set-Content -LiteralPath $receipt -Value "$timestamp $name Relay connected" -Encoding UTF8
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        $notice = New-Object System.Windows.Forms.NotifyIcon
        try {
            $notice.Icon = [System.Drawing.SystemIcons]::Information
            $notice.Visible = $true
            $notice.ShowBalloonTip(10000, 'Sim Hours Relay reconnected', $name, [System.Windows.Forms.ToolTipIcon]::Info)
            $until = [DateTime]::UtcNow.AddSeconds(11)
            while ([DateTime]::UtcNow -lt $until) {
                [System.Windows.Forms.Application]::DoEvents()
                Start-Sleep -Milliseconds 200
            }
        } finally {
            $notice.Dispose()
        }
        exit 0
    }
    Start-Sleep -Seconds 3
}
