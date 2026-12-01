[CmdletBinding()]
param(
    [Parameter(Position = 0)][string]$GameDir,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
$xmlRelative = 'Mods/Translations/Chinese.xml'
$backupName = 'PixelPiracyCN-backup'

function Find-Game {
    if ($GameDir) {
        $candidate = (Get-Item -LiteralPath $GameDir).FullName
        if (!(Test-Path -LiteralPath (Join-Path $candidate 'PixelPiracy.exe') -PathType Leaf)) {
            throw "所选目录中找不到 PixelPiracy.exe：$candidate"
        }
        return $candidate
    }

    $libraries = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in @(
        @('HKCU:\Software\Valve\Steam', 'SteamPath'),
        @('HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'),
        @('HKLM:\SOFTWARE\Valve\Steam', 'InstallPath')
    )) {
        $value = Get-ItemProperty -LiteralPath $entry[0] -Name $entry[1] -ErrorAction SilentlyContinue
        if ($value) { [void]$libraries.Add([string]$value.($entry[1])) }
    }
    foreach ($drive in [IO.DriveInfo]::GetDrives()) {
        if ($drive.DriveType -ne [IO.DriveType]::Fixed -or !$drive.IsReady) { continue }
        foreach ($suffix in 'Program Files (x86)\Steam', 'Program Files\Steam', 'Steam', 'SteamLibrary') {
            [void]$libraries.Add((Join-Path $drive.RootDirectory.FullName $suffix))
        }
    }
    foreach ($library in @($libraries)) {
        $vdf = Join-Path $library 'steamapps\libraryfolders.vdf'
        if (!(Test-Path -LiteralPath $vdf -PathType Leaf)) { continue }
        foreach ($line in [IO.File]::ReadAllLines($vdf)) {
            if ($line -match '^\s*"(?:path|\d+)"\s*"([^"]+)"\s*$') {
                [void]$libraries.Add($matches[1].Replace('\\','\'))
            }
        }
    }
    foreach ($library in $libraries) {
        $manifest = Join-Path $library 'steamapps\appmanifest_264140.acf'
        if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { continue }
        $match = [regex]::Match([IO.File]::ReadAllText($manifest), '"installdir"\s*"([^"]+)"')
        if (!$match.Success) { continue }
        $candidate = Join-Path (Join-Path $library 'steamapps\common') $match.Groups[1].Value
        if (Test-Path -LiteralPath (Join-Path $candidate 'PixelPiracy.exe') -PathType Leaf) {
            return (Get-Item -LiteralPath $candidate).FullName
        }
    }
    throw '没有找到 Steam 安装的 Pixel Piracy。请将包含 PixelPiracy.exe 的文件夹拖到 Install.cmd 或 Uninstall.cmd 上。'
}

function Assert-GameClosed {
    if (Get-Process -Name PixelPiracy -ErrorAction SilentlyContinue) {
        throw '请先退出正在运行的 Pixel Piracy，再重试。'
    }
}

function Get-Digest([string]$Path) {
    if (![IO.File]::Exists($Path)) { return $null }
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Get-Target([string]$Relative) {
    $name = $Relative.Replace('\','/')
    if ($name -ne $xmlRelative -and $name -notmatch '^PixelPiracy_Data/(?:[A-Za-z0-9 _.-]+/)*[A-Za-z0-9 _.-]+$') {
        throw "清单包含不支持的路径：$Relative"
    }
    $path = $game
    foreach ($part in $name.Split('/')) {
        if ($part.Trim() -ne $part -or $part.EndsWith('.') -or !$part) { throw "无效路径：$Relative" }
        $path = Join-Path $path $part
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "为保护原文件，请先检查此链接：$path"
        }
    }
    return $path
}

function Read-Utf8Json([string]$Path) {
    return ([IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8) | ConvertFrom-Json)
}

function Publish-File([string]$From, [string]$To) {
    if ([IO.File]::Exists($To)) {
        [IO.File]::Replace($From, $To, [System.Management.Automation.Language.NullString]::Value)
    } else {
        [IO.File]::Move($From, $To)
    }
}

function Copy-Range($InputStream, $OutputStream, [long]$Start, [long]$Count, [byte[]]$Buffer) {
    if ($Start -lt 0 -or $Start -gt $InputStream.Length -or $Count -lt 0 -or $Count -gt ($InputStream.Length - $Start)) {
        throw '补丁引用的文件区间无效。'
    }
    $InputStream.Position = $Start
    while ($Count -gt 0) {
        $read = $InputStream.Read($Buffer, 0, [int][Math]::Min([long]$Buffer.Length, $Count))
        if ($read -eq 0) { throw '读取原文件时提前到达文件末尾。' }
        $OutputStream.Write($Buffer, 0, $read)
        $Count -= $read
    }
}

function Build-PatchedFile($Spec, [string]$Original, [string]$Destination) {
    [IO.File]::Copy($Original, $Destination, $true)
    $source = [IO.File]::OpenRead($Original)
    try {
        $target = [IO.File]::Open($Destination, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        try {
            foreach ($edit in $Spec.edits) {
                $position = [long]$edit[0]
                if ($edit.Count -eq 3) {
                    $size = [long]$edit[2]
                    if ($position -lt 0 -or $size -lt 0 -or $position -gt $source.Length - $size) { throw '图像补丁超出原文件范围。' }
                    $target.Position = $position
                    $pixels = [IO.File]::OpenRead((Join-Path $PSScriptRoot 'pixels.dat'))
                    try { Copy-Range $pixels $target ([long]$edit[1]) $size (New-Object 'byte[]' 65536) }
                    finally { $pixels.Dispose() }
                    continue
                }
                $bytes = [Convert]::FromBase64String($edit[1])
                if ($position -lt 0 -or $position -gt $source.Length -or $bytes.Length -gt ($source.Length - $position)) {
                    throw '补丁写入位置超出了原文件范围。'
                }
                $target.Position = $position
                $target.Write($bytes, 0, $bytes.Length)
            }
            $target.Position = $source.Length
            $buffer = New-Object 'byte[]' (1024 * 1024)
            foreach ($operation in $Spec.append) {
                if ($operation.PSObject.Properties['copy']) {
                    Copy-Range $source $target ([long]$operation.copy[0]) ([long]$operation.copy[1]) $buffer
                } elseif ($operation.PSObject.Properties['data']) {
                    $bytes = [Convert]::FromBase64String($operation.data)
                    $target.Write($bytes, 0, $bytes.Length)
                } else { throw '未知的补丁操作。' }
            }
            $target.Flush($true)
        } finally { $target.Dispose() }
    } finally { $source.Dispose() }
}

function Get-Patch {
    $patchPath = Join-Path $PSScriptRoot 'patch.json'
    $patch = Read-Utf8Json $patchPath
    if ($patch.pixel_hash -notmatch '^[0-9a-f]{64}$' -or (Get-Digest (Join-Path $PSScriptRoot 'pixels.dat')) -ne $patch.pixel_hash) {
        throw '教程图像文件与清单不符，请重新解压完整汉化包。'
    }
    if ($patch.build -ne '12894221' -or $patch.xml_hash -notmatch '^[0-9a-f]{64}$' -or
        (Get-Digest (Join-Path $PSScriptRoot 'Chinese.xml')) -ne $patch.xml_hash) {
        throw '发布包不完整，或 Chinese.xml 与清单不符。请完整解压同一个版本的汉化包。'
    }
    return $patch
}

function New-Ledger($Patch) {
    $records = @()
    foreach ($file in $Patch.files) {
        if ($file.path -eq $xmlRelative) { throw '清单中有重复的语言文件。' }
        $records += [ordered]@{ path = [string]$file.path; before = $file.before; after = $file.after }
    }
    $records += [ordered]@{ path = $xmlRelative; before = (Get-Digest (Get-Target $xmlRelative)); after = $Patch.xml_hash }
    return [pscustomobject]@{ format = 1; build = $Patch.build; patchHash = (Get-Digest (Join-Path $PSScriptRoot 'patch.json')); files = $records }
}

function Check-Ledger($Ledger, [bool]$Fresh) {
    if ($Ledger.format -ne 1 -or $Ledger.build -ne '12894221' -or $Ledger.patchHash -notmatch '^[0-9a-f]{64}$') {
        throw '备份记录格式不符，已停止。'
    }
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($file in $Ledger.files) {
        $target = Get-Target $file.path
        if (!$seen.Add($target) -or $file.after -notmatch '^[0-9a-f]{64}$' -or
            ($null -ne $file.before -and $file.before -notmatch '^[0-9a-f]{64}$') -or
            ($file.path -ne $xmlRelative -and $null -eq $file.before)) {
            throw "补丁或备份清单有误：$($file.path)"
        }
        $actual = Get-Digest $target
        if ($actual -ne $file.before -and ($Fresh -or $actual -ne $file.after)) {
            throw "文件与记录的版本不符，已停止以保护现有改动。请检查：$target"
        }
    }
    if (!$seen.Contains((Get-Target $xmlRelative))) { throw '备份清单缺少语言文件。' }
}

function Remove-OwnedFile([string]$Path) {
    if (![IO.File]::Exists($Path)) { return }
    if (([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint)) { throw "发现意外链接：$Path" }
    [IO.File]::Delete($Path)
}

function Apply-Package {
    Assert-GameClosed
    $ledgerPath = Join-Path $backupDir 'state.json'
    if ((Test-Path -LiteralPath $backupDir) -and ((Get-Item -LiteralPath $backupDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "备份目录是链接，请先检查：$backupDir"
    }
    if ([IO.File]::Exists($ledgerPath) -and (([IO.File]::GetAttributes($ledgerPath) -band [IO.FileAttributes]::ReparsePoint))) {
        throw "备份记录是链接，请先检查：$ledgerPath"
    }

    $fresh = ![IO.File]::Exists($ledgerPath)
    if ($fresh -and $Uninstall) { Write-Host '当前没有需要卸载的汉化补丁。'; return }
    if (!$Uninstall) { $patch = Get-Patch }
    if ($fresh) {
        if ([IO.Directory]::Exists($backupDir)) {
            $unknown = @(Get-ChildItem -LiteralPath $backupDir -Force | Where-Object { $_.Name -ne 'state.new' -or $_.PSIsContainer -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) })
            if ($unknown.Count) { throw "已有同名备份目录且缺少安装记录，请先检查：$backupDir" }
        }
        $ledger = New-Ledger $patch
    } else {
        $ledger = Read-Utf8Json $ledgerPath
        if (!$Uninstall -and (Get-Digest (Join-Path $PSScriptRoot 'patch.json')) -ne $ledger.patchHash) {
            throw '这里已装有另一版汉化。请先运行 Uninstall.cmd 还原原版，再安装新版。'
        }
    }
    Check-Ledger $ledger $fresh

    [void][IO.Directory]::CreateDirectory($backupDir)
    if ($fresh) {
        $newLedger = Join-Path $backupDir 'state.new'
        [IO.File]::WriteAllText($newLedger, (ConvertTo-Json -InputObject $ledger -Depth 6), [Text.Encoding]::UTF8)
        [IO.File]::Move($newLedger, $ledgerPath)
    }
    $pending = New-Object 'System.Collections.Generic.List[object]'
    # Empty temporary files can survive a power loss. Only touch this installer's known names.
    for ($i = 0; $i -lt $ledger.files.Count; $i++) {
        $file = $ledger.files[$i]
        $target = Get-Target $file.path
        $original = Join-Path $backupDir "$i.original"
        $staged = Join-Path $backupDir "$i.stage"
        $old = Join-Path $backupDir "$i.old"
        foreach ($owned in @($staged, $old, $original)) {
            if ((Test-Path -LiteralPath $owned) -and ((Get-Item -LiteralPath $owned -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "发现意外链接：$owned" }
        }
        Remove-OwnedFile $staged
        Remove-OwnedFile $old
        $current = Get-Digest $target
        if ($current -ne $file.before -and $current -ne $file.after) { throw "准备过程中检测到文件已变更：$target" }
        $desired = $file.after
        if ($Uninstall) { $desired = $file.before }
        # Back up before the first change; reconstruct an interrupted backup only from an exact original.
        if ($null -ne $file.before -and (!$Uninstall -or $current -ne $desired)) {
            if (![IO.File]::Exists($original)) {
                if ($current -ne $file.before) { throw "缺少原版备份：$original" }
                [IO.File]::Copy($target, $staged)
                if ((Get-Digest $staged) -ne $file.before) { throw "原文件备份校验失败：$target" }
                [IO.File]::Move($staged, $original)
            } elseif ((Get-Digest $original) -ne $file.before) { throw "原版备份校验失败：$original" }
        }
        if ($current -eq $desired) { continue }
        if ($null -ne $desired) {
            if ($Uninstall) {
                [IO.File]::Copy($original, $staged)
            } elseif ($file.path -eq $xmlRelative) {
                [IO.File]::Copy((Join-Path $PSScriptRoot 'Chinese.xml'), $staged)
            } else {
                Build-PatchedFile $patch.files[$i] $original $staged
            }
            if ((Get-Digest $staged) -ne $desired) { throw "生成文件校验失败：$target" }
        }
        [void]$pending.Add([pscustomobject]@{ target=$target; staged=$staged; old=$old; current=$current; desired=$desired })
    }

    Assert-GameClosed
    $applied = New-Object 'System.Collections.Generic.List[object]'
    try {
        foreach ($item in $pending) {
            if ((Get-Digest $item.target) -ne $item.current) { throw "检测到其他程序修改了文件：$($item.target)" }
            if ($null -eq $item.desired) {
                [IO.File]::Move($item.target, $item.old)
            } elseif ($null -eq $item.current) {
                [IO.File]::Move($item.staged, $item.target)
            } else { [IO.File]::Replace($item.staged, $item.target, $item.old) }
            [void]$applied.Add($item)
        }
    } catch {
        $failure = $_
        for ($j = $applied.Count - 1; $j -ge 0; $j--) {
            $item = $applied[$j]
            if ((Get-Digest $item.target) -ne $item.desired) { throw "回滚时发现文件已被其他程序修改，原件已保留在 $backupDir。失败原因：$failure" }
            if ($null -eq $item.current) { Remove-OwnedFile $item.target }
            else { Publish-File $item.old $item.target }
        }
        throw $failure
    }
    foreach ($item in $applied) { Remove-OwnedFile $item.old }
    if ($Uninstall) {
        for ($i = 0; $i -lt $ledger.files.Count; $i++) { Remove-OwnedFile (Join-Path $backupDir "$i.original") }
        Remove-OwnedFile $ledgerPath
        if (@([IO.Directory]::EnumerateFileSystemEntries($backupDir)).Count -eq 0) { [IO.Directory]::Delete($backupDir) }
        Write-Host '卸载完成，游戏文件及原有语言文件均已还原。'
    } else {
        Write-Host '安装完成。可以从 Steam 启动 Pixel Piracy。'
        Write-Host "原件备份保存在 $backupDir"
    }
}

$lock = $null
try {
    $game = Find-Game
    Write-Host "游戏目录：$game"
    $backupDir = Join-Path $game $backupName
    $lockPath = Join-Path $game 'PixelPiracyCN.lock'
    if ((Test-Path -LiteralPath $lockPath) -and ((Get-Item -LiteralPath $lockPath -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "安装锁是链接：$lockPath" }
    try {
        $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch { throw "无法锁定游戏目录。请检查写入权限，并关闭其他正在运行的安装程序。$($_.Exception.Message)" }
    Apply-Package
    $exitCode = 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    $exitCode = 1
} finally {
    if ($lock) {
        $lock.Dispose()
        try { [IO.File]::Delete($lockPath) } catch [IO.IOException] { }
    }
}
exit $exitCode

