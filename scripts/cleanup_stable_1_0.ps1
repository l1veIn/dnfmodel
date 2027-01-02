<#
Apply the exact stable-1.0 obsolete-package cleanup plan.

Default: read-only preflight. -Apply: delete only the individually verified
files in the plan. There is no recursive deletion, directory deletion,
process control, game mutation, or inferred path enumeration for deletion.
#>
[CmdletBinding()]
param(
    [Parameter()]
    [ValidateNotNullOrEmpty()]
    [string] $Plan = 'D:\dnfmodel\output\stable_1_0_audit\cleanup_plan.json',

    [Parameter()]
    [string] $ReceiptDirectory,

    [Parameter()]
    [switch] $Apply
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Workspace = [System.IO.Path]::GetFullPath('D:\dnfmodel')
$OutputRoot = [System.IO.Path]::GetFullPath('D:\dnfmodel\output')
$AuditRoot = [System.IO.Path]::GetFullPath('D:\dnfmodel\output\stable_1_0_audit')
$Comparison = [System.StringComparison]::OrdinalIgnoreCase
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$UnixEpochTicks = [long] 621355968000000000
$StableVersions = @{
    'A_Claude_FGunner' = 14
    'A_GPTDragon_FSlayer' = 7
    'A_FatfishWhaleMaid_FMage' = 6
}
$RequiredStable = @{
    'D:\dnfmodel\output\claude_gunner_v14\A_Claude_FGunner_v14.NPK' = '1e1a0058e069ed01a3d8ac2b0150169a8eb4257de19594ab52d4470b2fe4f6a0'
    'D:\dnfmodel\output\gpt_dragon_slayer_v07\A_GPTDragon_FSlayer_v07.NPK' = '2deed06dd68ee5d53cc6c62db39ad98d7c8ade7dba25dfc21ddbd6089cc615ae'
    'D:\dnfmodel\output\fatfish_whale_maid_v06\A_FatfishWhaleMaid_FMage_v06.NPK' = 'fb1b0d18208d5c058207f81c1c0355b2b7bd0ea3c372d8a9ae36fefdf07a8823'
    'D:\dnfmodel\output\claude_gunner_v14\A_Claude_FGunner_v14.zip' = '0a9791c6e53c53a556b8e1a9eaf59754dae72d498fd823fba1e69c612d8e1459'
}
$LegacyZip = [System.IO.Path]::GetFullPath('D:\dnfmodel\output\fatfish_whale_maid_v01_before_regrade\fatfish_whale_maid_v01.zip')
$SupplementalLegacyZips = @(
    'D:\dnfmodel\output\claude_gunner_v02.zip',
    'D:\dnfmodel\output\claude_gunner_v10.zip',
    'D:\dnfmodel\output\gpt_dragon_slayer_v03.zip'
)

function Assert-Condition {
    param([bool] $Condition, [string] $Message)
    if (-not $Condition) { throw $Message }
}

function Get-PropertyValue {
    param([object] $Object, [string] $Name, [object] $Default = $null)
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $Default }
    return $property.Value
}

function Assert-AbsoluteLocalPath {
    param([string] $Value)
    Assert-Condition (-not [string]::IsNullOrWhiteSpace($Value)) 'An absolute file path is required.'
    # Reject drive-relative, UNC, provider-qualified and alternate-data-stream paths.
    Assert-Condition ($Value -match '^[A-Za-z]:[\\/]') ('Not a fully qualified local path: ' + $Value)
    $full = [System.IO.Path]::GetFullPath($Value)
    Assert-Condition ($full.Substring(2).IndexOf(':') -lt 0) ('Alternate data streams are forbidden: ' + $Value)
    return $full
}

function Assert-Within {
    param([string] $Path, [string] $Root, [string] $Purpose)
    $prefix = $Root.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
    Assert-Condition ($Path.StartsWith($prefix, $Comparison)) ($Purpose + ' escaped its fixed root: ' + $Path)
}

function Assert-NoReparseChain {
    param([string] $Path)
    $cursor = Get-Item -LiteralPath $Path -Force
    while ($null -ne $cursor) {
        Assert-Condition (($cursor.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) ('Reparse point forbidden: ' + $cursor.FullName)
        if ($cursor -is [System.IO.FileInfo]) { $cursor = $cursor.Directory }
        else { $cursor = $cursor.Parent }
    }
}

function Resolve-ReceiptDirectory {
    param([string] $Value, [bool] $Explicit)
    if (-not $Explicit) {
        Assert-NoReparseChain $AuditRoot
        return $AuditRoot
    }
    $full = (Assert-AbsoluteLocalPath $Value).TrimEnd('\', '/')
    # An explicit destination must be a separate child, never the first
    # cleanup's audit root or a sibling with a matching textual prefix.
    Assert-Within $full $AuditRoot 'Receipt directory'
    $ancestor = $full
    while (-not (Test-Path -LiteralPath $ancestor)) {
        $ancestor = [System.IO.Path]::GetDirectoryName($ancestor)
        Assert-Condition (-not [string]::IsNullOrWhiteSpace($ancestor)) 'Receipt directory has no existing parent.'
    }
    $item = Get-Item -LiteralPath $ancestor -Force
    Assert-Condition ($item -is [System.IO.DirectoryInfo]) ('Receipt parent is not a directory: ' + $ancestor)
    Assert-NoReparseChain $ancestor
    if ($ancestor.Equals($full, $Comparison)) {
        Assert-Condition ($null -eq (Get-ChildItem -LiteralPath $full -Force | Select-Object -First 1)) ('Receipt directory must be new or empty: ' + $full)
    }
    return $full
}

function Resolve-PlainFile {
    param([string] $Value)
    $full = Assert-AbsoluteLocalPath $Value
    $resolved = Resolve-Path -LiteralPath $full
    Assert-Condition ($resolved.Provider.Name -eq 'FileSystem') ('Not a filesystem path: ' + $Value)
    $canonical = [System.IO.Path]::GetFullPath($resolved.ProviderPath)
    $item = Get-Item -LiteralPath $canonical -Force
    Assert-Condition ($item -is [System.IO.FileInfo]) ('Expected a file, not a directory: ' + $canonical)
    Assert-NoReparseChain $canonical
    return $canonical
}

function Assert-AllowedCandidate {
    param([string] $Path)
    Assert-Within $Path $OutputRoot 'Delete target'
    foreach ($stablePath in $RequiredStable.Keys) {
        Assert-Condition (-not $Path.Equals($stablePath, $Comparison)) ('Stable package is never a cleanup target: ' + $Path)
    }
    if ($Path.Equals($LegacyZip, $Comparison)) { return }
    foreach ($legacyPath in $SupplementalLegacyZips) {
        if ($Path.Equals($legacyPath, $Comparison)) { return }
    }
    $name = [System.IO.Path]::GetFileName($Path)
    $pattern = '^(?<prefix>A_Claude_FGunner|A_GPTDragon_FSlayer|A_FatfishWhaleMaid_FMage)_v(?<version>[0-9]{1,3})(?:_preview[0-9]*)?\.(?:NPK(?:\.original)?|zip)$'
    $match = [regex]::Match($name, $pattern, [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
    Assert-Condition $match.Success ('Not an explicitly permitted project package filename: ' + $name)
    $prefix = $match.Groups['prefix'].Value
    $version = [int] $match.Groups['version'].Value
    Assert-Condition ($StableVersions.ContainsKey($prefix)) ('Unknown cleanup project: ' + $name)
    Assert-Condition ($version -lt [int] $StableVersions[$prefix]) ('Current or future package cannot be retired: ' + $name)
}

function Get-Sha256 {
    param([string] $Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-Sha256Text {
    param([object] $Value, [string] $Purpose)
    Assert-Condition ($Value -is [string] -and $Value -match '^[a-fA-F0-9]{64}$') ('Invalid SHA256 for ' + $Purpose)
}

function Assert-CandidateUnchanged {
    param([object] $Record)
    $path = Resolve-PlainFile $Record.path
    Assert-AllowedCandidate $path
    $item = Get-Item -LiteralPath $path -Force
    Assert-Condition ($item.Length -eq $Record.bytes) ('Candidate size changed: ' + $path)
    if ($null -ne $Record.mtime_ns) {
        $actualNs = [long] (($item.LastWriteTimeUtc.Ticks - $UnixEpochTicks) * 100)
        Assert-Condition ($actualNs -eq $Record.mtime_ns) ('Candidate modification time changed: ' + $path)
    }
    Assert-Condition ((Get-Sha256 $path) -eq $Record.sha256) ('Candidate SHA256 changed: ' + $path)
}

function Assert-ProtectedUnchanged {
    param([object] $Protected)
    foreach ($path in $Protected.Keys) {
        $resolved = Resolve-PlainFile $path
        Assert-Condition ((Get-Sha256 $resolved) -eq $Protected[$path]) ('Protected file SHA256 changed: ' + $path)
    }
}

function Get-ClientTimestamp {
    return [System.DateTimeOffset]::UtcNow.ToOffset([System.TimeSpan]::FromHours(8)).ToString('o')
}

function Write-JsonNew {
    param([string] $Path, [object] $Value)
    $full = Assert-AbsoluteLocalPath $Path
    Assert-Within $full $AuditRoot 'Receipt'
    Assert-NoReparseChain ([System.IO.Path]::GetDirectoryName($full))
    Assert-Condition (-not (Test-Path -LiteralPath $full)) ('Refusing to overwrite cleanup history: ' + $full)
    $temporary = $full + '.writing'
    Assert-Condition (-not (Test-Path -LiteralPath $temporary)) ('Unfinished receipt exists: ' + $temporary)
    $json = ($Value | ConvertTo-Json -Depth 20) + [Environment]::NewLine
    $stream = [System.IO.File]::Open($temporary, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $bytes = $Utf8NoBom.GetBytes($json)
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    }
    finally { $stream.Dispose() }
    # Both fixed, verified targets are in the audit directory; no directory move.
    Move-Item -LiteralPath $temporary -Destination $full
}

# Preflight builds only an in-memory immutable list. No delete target is
# inferred from directory contents or passed through a second shell.
$explicitReceiptDirectory = $PSBoundParameters.ContainsKey('ReceiptDirectory')
$receiptRoot = Resolve-ReceiptDirectory $ReceiptDirectory $explicitReceiptDirectory
$planPath = Resolve-PlainFile (Assert-AbsoluteLocalPath $Plan)
Assert-Within $planPath $AuditRoot 'Cleanup plan'
$planSha = Get-Sha256 $planPath
$data = [System.IO.File]::ReadAllText($planPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
$authorization = Get-PropertyValue $data 'authorization'
Assert-Condition ($null -ne $authorization -and -not [string]::IsNullOrWhiteSpace([string] $authorization)) 'The reviewed plan must record the explicit cleanup authorization.'
$rows = @(Get-PropertyValue $data 'files')
Assert-Condition ($rows.Count -gt 0 -and $null -ne $rows[0]) 'Cleanup plan has no explicit candidate files.'
$protectedObject = Get-PropertyValue $data 'protected_sha256'
Assert-Condition ($null -ne $protectedObject) 'Cleanup plan must include protected_sha256.'
$protected = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($property in $protectedObject.PSObject.Properties) {
    Assert-Sha256Text $property.Value $property.Name
    $path = Resolve-PlainFile ([string] $property.Name)
    Assert-Condition (-not $protected.ContainsKey($path)) ('Duplicate protected path: ' + $path)
    $protected.Add($path, $property.Value.ToLowerInvariant())
}
foreach ($path in $RequiredStable.Keys) {
    Assert-Condition ($protected.ContainsKey($path) -and $protected[$path] -eq $RequiredStable[$path]) ('Missing fixed stable-package protection: ' + $path)
}
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
$candidates = New-Object 'System.Collections.Generic.List[object]'
$plannedBytes = [long] 0
foreach ($row in $rows) {
    $value = Get-PropertyValue $row 'absolute_path'
    Assert-Condition ($value -is [string]) 'Each candidate must have absolute_path.'
    $path = Resolve-PlainFile $value
    Assert-AllowedCandidate $path
    Assert-Condition (-not $protected.ContainsKey($path)) ('A candidate is protected by the plan: ' + $path)
    Assert-Condition ($seen.Add($path)) ('Duplicate cleanup path: ' + $path)
    $expectedBytes = Get-PropertyValue $row 'bytes'
    Assert-Condition ($null -ne $expectedBytes -and [long] $expectedBytes -gt 0 -and [decimal] $expectedBytes -eq [long] $expectedBytes) ('Invalid candidate byte count: ' + $path)
    $expectedSha = Get-PropertyValue $row 'sha256'
    Assert-Sha256Text $expectedSha $path
    $mtime = Get-PropertyValue $row 'mtime_ns'
    $candidate = [pscustomobject] @{
        path = $path
        bytes = [long] $expectedBytes
        sha256 = $expectedSha.ToLowerInvariant()
        mtime_ns = $(if ($null -eq $mtime) { $null } else { [long] $mtime })
        reason = Get-PropertyValue $row 'reason' ''
    }
    Assert-CandidateUnchanged $candidate
    $candidates.Add($candidate)
    $plannedBytes += $candidate.bytes
}
$expectedTotal = Get-PropertyValue $data 'expected_bytes'
Assert-Condition ($null -ne $expectedTotal -and [long] $expectedTotal -eq $plannedBytes) 'Plan expected_bytes does not match the explicit candidate sum.'
Assert-ProtectedUnchanged $protected
Assert-Condition ((Get-Sha256 $planPath) -eq $planSha) 'The cleanup plan changed during preflight.'

if (-not $Apply) {
    [pscustomobject] @{
        passed = $true
        applied = $false
        plan = $planPath
        plan_sha256 = $planSha
        receipt_directory = $receiptRoot
        candidate_file_count = $candidates.Count
        expected_bytes = $plannedBytes
        expected_gib = [math]::Round($plannedBytes / 1GB, 4)
        protected_file_count = $protected.Count
        recursive_deletion = $false
        note = 'Read-only preflight passed; use -Apply only for this reviewed exact plan.'
    } | ConvertTo-Json -Depth 5
    return
}

$receiptRoot = Resolve-ReceiptDirectory $ReceiptDirectory $explicitReceiptDirectory
if (-not (Test-Path -LiteralPath $receiptRoot)) {
    # The absolute child path and its existing ancestors were checked above.
    $null = [System.IO.Directory]::CreateDirectory($receiptRoot)
}
Assert-NoReparseChain $receiptRoot
$logPath = Join-Path $receiptRoot 'deleted_files.jsonl'
$receiptPath = Join-Path $receiptRoot 'cleanup_receipt.json'
foreach ($history in @($logPath, $receiptPath, ($receiptPath + '.writing'))) {
    Assert-Condition (-not (Test-Path -LiteralPath $history)) ('Existing cleanup history requires review before retrying: ' + $history)
}
Assert-NoReparseChain $receiptRoot
$startedAt = Get-ClientTimestamp
$deletedBytes = [long] 0
$deletedCount = 0
$failure = $null
$postChecksPassed = $false
$stream = [System.IO.File]::Open($logPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read)
$writer = New-Object System.IO.StreamWriter($stream, $Utf8NoBom, 4096, $true)
try {
    foreach ($candidate in $candidates) {
        # Re-resolve and recheck each exact target immediately before mutation.
        Assert-CandidateUnchanged $candidate
        Assert-Condition (-not $protected.ContainsKey($candidate.path)) ('Delete target became protected: ' + $candidate.path)
        Remove-Item -LiteralPath $candidate.path -Force
        Assert-Condition (-not (Test-Path -LiteralPath $candidate.path)) ('Delete did not remove the file: ' + $candidate.path)
        $deletedBytes += $candidate.bytes
        $deletedCount += 1
        $entry = [ordered] @{
            deleted_at = Get-ClientTimestamp
            path = $candidate.path
            bytes = $candidate.bytes
            sha256 = $candidate.sha256
            reason = $candidate.reason
        }
        $writer.WriteLine(($entry | ConvertTo-Json -Depth 5 -Compress))
        $writer.Flush()
        $stream.Flush($true)
    }
    foreach ($candidate in $candidates) {
        Assert-Condition (-not (Test-Path -LiteralPath $candidate.path)) ('Deleted target reappeared: ' + $candidate.path)
    }
    Assert-ProtectedUnchanged $protected
    Assert-Condition ((Get-Sha256 $planPath) -eq $planSha) 'Plan changed during cleanup.'
    Assert-Condition ($deletedCount -eq $candidates.Count -and $deletedBytes -eq $plannedBytes) 'Actual deletion totals differ from the reviewed plan.'
    $postChecksPassed = $true
}
catch { $failure = $_ }
finally {
    $writer.Dispose()
    $stream.Dispose()
    $remaining = @($candidates | Where-Object { Test-Path -LiteralPath $_.path } | ForEach-Object { $_.path })
    $receipt = [ordered] @{
        passed = $postChecksPassed
        applied = $true
        completed = $postChecksPassed
        started_at = $startedAt
        completed_at = Get-ClientTimestamp
        plan = $planPath
        plan_sha256 = $planSha
        receipt_directory = $receiptRoot
        authorization = $authorization
        planned_file_count = $candidates.Count
        planned_bytes = $plannedBytes
        deleted_file_count = $deletedCount
        deleted_bytes = $deletedBytes
        deleted_gib = [math]::Round($deletedBytes / 1GB, 4)
        protected_file_count = $protected.Count
        protected_hashes_unchanged = $postChecksPassed
        remaining_targets = $remaining
        deletion_log = $logPath
        recursive_deletion = $false
        directories_deleted = 0
        game_files_changed = $false
        error = $(if ($null -eq $failure) { $null } else { $failure.Exception.Message })
    }
    Write-JsonNew $receiptPath $receipt
}
if ($null -ne $failure) { throw $failure }
$receipt | ConvertTo-Json -Depth 6
