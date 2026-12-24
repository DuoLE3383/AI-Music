# Builds ACE-Step's engine (acestep.cpp's ace-server) for Windows the first time, then runs it for Song Maker.
# Uses Vulkan, which works on AMD, Intel and NVIDIA cards. It asks nothing: other folders go in -Models and -Source.
#   powershell -ExecutionPolicy Bypass -File start-ace.ps1
# It installs nothing and deletes nothing: when a tool is missing it prints the command to run.
param(
    [string]$Models = 'F:\Models\ACE-Step-1.5',
    [string]$Source = 'F:\acestep.cpp',
    [int]$Port = 3941,
    [switch]$Rebuild
)
$ErrorActionPreference = 'Stop'
$repo = 'https://github.com/ServeurpersoCom/acestep.cpp'
$commit = 'dea01b490beb0a58dfd6d4b8d37bfb8392236176' # the version Song Maker was written for

function Stop-With([string]$text) { Write-Host $text -ForegroundColor Red; exit 1 }
function Invoke-Tool([string]$tool, [string[]]$arguments) {
    & $tool @arguments
    if ($LASTEXITCODE -ne 0) { Stop-With "$tool failed (code $LASTEXITCODE). The lines above say why." }
}

if (-not (Test-Path -LiteralPath $Models -PathType Container)) { Stop-With "The model folder $Models does not exist. Give the right one with -Models." }
foreach ($kind in 'acestep-v15-', 'Qwen3-Embedding-', 'vae-') {
    if (-not (Get-ChildItem -LiteralPath $Models -File | Where-Object { $_.Name -like "$kind*.gguf" })) {
        Stop-With "$Models has no $kind*.gguf. Give the folder with the model files with -Models."
    }
}

$build = Join-Path $Source 'build-vulkan'
$server = Join-Path (Join-Path $build 'Release') 'ace-server.exe'
if ($Rebuild -or -not (Test-Path -LiteralPath $server)) {
    # a program installed a moment ago is only on the PATH of new windows: read it again
    $env:Path = @($env:Path, [Environment]::GetEnvironmentVariable('Path', 'Machine'),
        [Environment]::GetEnvironmentVariable('Path', 'User')) -join [IO.Path]::PathSeparator
    if (-not $env:VULKAN_SDK) { $env:VULKAN_SDK = [Environment]::GetEnvironmentVariable('VULKAN_SDK', 'Machine') }

    $missing = @()
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { $missing += 'winget install -e --id Git.Git' }
    if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) { $missing += 'winget install -e --id Kitware.CMake' }
    if (-not $env:VULKAN_SDK) { $missing += 'winget install -e --id KhronosGroup.VulkanSDK' }
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $compiler = if (Test-Path -LiteralPath $vswhere) {
        & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    }
    if (-not $compiler) {
        $missing += 'winget install -e --id Microsoft.VisualStudio.2022.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"'
    }
    if ($missing) {
        Stop-With ("Some tools are missing. Run these in PowerShell on Windows, then start this again:`n`n" + ($missing -join "`n"))
    }

    if (-not (Test-Path -LiteralPath $Source)) {
        Write-Host "$Source does not exist: downloading the acestep.cpp source there."
        Invoke-Tool git @('clone', $repo, $Source)
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Source '.git'))) {
        Stop-With "$Source exists but is not a git checkout. Choose another folder with -Source."
    }
    if ((& git -C $Source rev-parse HEAD) -ne $commit) {
        Invoke-Tool git @('-C', $Source, 'fetch', 'origin', $commit)
        Invoke-Tool git @('-C', $Source, 'checkout', $commit)
    }
    Invoke-Tool git @('-C', $Source, 'submodule', 'update', '--init')
    # the compilers inherit these: at most 24 threads, after everything else, so the PC stays usable
    $self = Get-Process -Id $PID
    $before = $self.ProcessorAffinity, $self.PriorityClass
    if ([Environment]::ProcessorCount -gt 24) { $self.ProcessorAffinity = [IntPtr]0xFFFFFF }
    $self.PriorityClass = 'BelowNormal'
    # CMake finds Visual Studio's compiler by itself
    Invoke-Tool cmake @('-S', $Source, '-B', $build, '-A', 'x64', '-DGGML_VULKAN=ON')
    Invoke-Tool cmake @('--build', $build, '--config', 'Release', '--target', 'ace-server', '--parallel', '12')
    $self.ProcessorAffinity, $self.PriorityClass = $before
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    Stop-With "Port $Port is already in use. ACE-Step is probably running: open Song Maker."
}
Write-Host "Starting ACE-Step (Vulkan) on port $Port. Leave this window open; Ctrl+C stops it."
# only this computer can reach it
& $server --host 127.0.0.1 --port $Port --models $Models
exit $LASTEXITCODE
