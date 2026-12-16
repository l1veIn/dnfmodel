# Bootstrapping only. See https://pypi.org/project/uv/0.12.0/#files.
# Save with a UTF-8 BOM for Windows PowerShell 5.1.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$dir = Join-Path $PSScriptRoot '..\..\.local\uv-0.12.0'
$exe = Join-Path $dir 'uv.exe'
$uri = 'https://files.pythonhosted.org/packages/cb/27/c3da5b9136925ea2bc9209f7cabbfae12fd191f778456ead0f2d6de446a7/uv-0.12.0-py3-none-win_amd64.whl'
$wheelHash = 'FFDFED09A23E67EF6FACF1D4DB978A3CD73A886674644131A11A933FD746904A'
$exeHash = '268CD62B99395EB53825795518E067E4B27EC4B445175DF343824689F307C807'

function Get-WorkbenchSha256([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $file = [IO.File]::OpenRead($Path)
    try {
        return [BitConverter]::ToString($sha.ComputeHash($file)).Replace('-', '')
    } finally {
        $file.Dispose()
        $sha.Dispose()
    }
}

try {
    if (($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') -and ($env:PROCESSOR_ARCHITEW6432 -ne 'AMD64')) {
        throw 'Automatic Python setup requires Windows x64.'
    }
    if (Test-Path -LiteralPath $exe) {
        if ((Get-WorkbenchSha256 $exe) -ne $exeHash) {
            throw "SHA-256 mismatch. Check the existing file $exe"
        }
        exit 0
    }
    if ($env:DNF_WORKBENCH_OFFLINE -eq '1') { throw 'DNF_WORKBENCH_OFFLINE=1' }
    [IO.Directory]::CreateDirectory($dir) | Out-Null
    Write-Output '未找到可用的 Python。正在从 PyPI 获取 uv 0.12.0（20 MB），校验后将在工作台目录内准备 Python。'
    $wheel = Join-Path $dir ([IO.Path]::GetRandomFileName())
    $tempExe = Join-Path $dir ([IO.Path]::GetRandomFileName())
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $wheel -TimeoutSec 150
        if ((Get-WorkbenchSha256 $wheel) -ne $wheelHash) {
            throw 'Downloaded uv wheel failed SHA-256 verification.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $archive = [IO.Compression.ZipFile]::OpenRead($wheel)
        try {
            $entry = $archive.GetEntry('uv-0.12.0.data/scripts/uv.exe')
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $tempExe)
        } finally { $archive.Dispose() }
        if ((Get-WorkbenchSha256 $tempExe) -ne $exeHash) {
            throw 'Extracted uv.exe failed SHA-256 verification.'
        }
        [IO.File]::Move($tempExe, $exe)
    } finally {
        [IO.File]::Delete($wheel)
        [IO.File]::Delete($tempExe)
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    Write-Output '无法自动准备 Python。可在下方官方页面安装 64 位 Python 3.12，勾选 Add Python to PATH 后重新打开工作台。'
    exit 3
}
