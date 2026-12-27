[CmdletBinding()]
param(
    [string]$BindAddress = '127.0.0.1',
    [ValidateRange(1,65535)][int]$Port = 8177,
    [ValidateRange(1,24)][int]$Hours = 6,
    [ValidateRange(0,400)][int]$Pages = 5,
    [string]$ProfileFile,
    [switch]$Demo
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Crie o ambiente .venv e instale requirements.txt conforme o README.'
}
$arguments = @((Join-Path $PSScriptRoot 'app.py'), 'serve', '--host', $BindAddress, '--port', $Port)
if ($Demo) {
    $arguments += '--demo'
} else {
    $arguments += @('--every', $Hours, '--pages', $Pages)
    if ($ProfileFile) {
        $arguments += @('--profile', (Resolve-Path -LiteralPath $ProfileFile).Path)
    }
}
& $python @arguments
exit $LASTEXITCODE
