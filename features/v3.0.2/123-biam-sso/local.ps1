param(
    [Parameter(Mandatory)][ValidateSet('build', 'up', 'check', 'status', 'stop')]
    [string]$Action,
    [string]$Standalone = 'D:/work/2026/公司智能枢纽/codes/digitalemployeeplatform-local/standalone',
    [switch]$BiamNetwork
)

$ErrorActionPreference = 'Stop'
$standalonePath = (Resolve-Path -LiteralPath $Standalone).Path
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot/../../..").Path
$env:BIAM_REPO = $repo.Replace('\', '/')
$composeArgs = @('compose', '--project-directory', $standalonePath, '--env-file', "$standalonePath/.env",
    '-p', 'biam-local', '-f', "$standalonePath/compose.yaml", '-f', "$PSScriptRoot/compose.local.yaml")
if ($BiamNetwork) {
    $composeArgs += @('-f', "$PSScriptRoot/compose.biam-egress.yaml")
}

function Invoke-Docker([string[]]$DockerArgs) {
    & docker @DockerArgs
    if ($LASTEXITCODE -ne 0) { throw "Docker exited with code $LASTEXITCODE" }
}

switch ($Action) {
    'build' {
        foreach ($component in @('backend', 'frontend')) {
            Invoke-Docker @('build', '--network', 'none', '--pull=false', '-t', "local/biam-${component}:123",
                '-f', "$PSScriptRoot/$component.local.Dockerfile", "$repo/src/$component")
        }
    }
    'up'     { Invoke-Docker ($composeArgs + @('up', '-d', '--pull', 'never', '--wait', 'frontend')) }
    'check'  { Invoke-Docker ($composeArgs + @('config', '--quiet')) }
    'status' { Invoke-Docker ($composeArgs + @('ps', '-a')) }
    'stop'   { Invoke-Docker ($composeArgs + @('stop')) }
}
