param(
    [ValidateSet("live", "sunny", "rain", "cloudy", "snow")][string]$Weather = "live",
    [string]$Python = "$env:USERPROFILE\.venvs\presencegate-demo\Scripts\python.exe"
)
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python not found: $Python. See README Windows demo setup."
}
$demoArgs = @("-B", (Join-Path $PSScriptRoot "PresenceGate.py"), "--demo")
if ($Weather -ne "live") { $demoArgs += @("--demo-weather", $Weather) }
& $Python @demoArgs
exit $LASTEXITCODE
