$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
& $python -X utf8 (Join-Path $PSScriptRoot 'fruit.py') @args
exit $LASTEXITCODE
