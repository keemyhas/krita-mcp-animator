# Installs Krita MCP Bridge plugin into Krita's Windows user pykrita directory
$ErrorActionPreference = 'Stop'
$repoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$srcPlugin = Join-Path $repoDir 'krita_plugin'
$destPyKrita = Join-Path $env:APPDATA 'krita\pykrita'

New-Item -ItemType Directory -Force -Path $destPyKrita | Out-Null
Copy-Item -LiteralPath (Join-Path $srcPlugin 'krita_mcp_bridge.desktop') -Destination $destPyKrita -Force
Copy-Item -LiteralPath (Join-Path $srcPlugin 'krita_mcp_bridge') -Destination $destPyKrita -Recurse -Force

Write-Host "Installed Krita MCP Bridge to: $destPyKrita" -ForegroundColor Green
Write-Host "Next: Open Krita -> Settings -> Configure Krita -> Python Plugin Manager -> enable 'Krita MCP Bridge' -> restart Krita."
