<#
.SYNOPSIS
Tests displayed text against the NGUI bitmap font actually selected for Chinese.
.DESCRIPTION
Supports Windows Steam build 12894221 (Unity 4.7.2f1). XML files are checked
by String element value, JSON/TSV rows by their final column, and TXT files in full.
Throws on missing glyphs and includes their locations. Reads only.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$GameDir,
    [Parameter(Mandatory)] [string[]]$TextPaths,
    [switch]$VerifyFontLinks
)
$ErrorActionPreference = 'Stop'

function Read-AssetObject([string]$Path, [int]$ObjectId, [int]$ClassId) {
    $stream = [IO.File]::OpenRead($Path)
    $reader = [IO.BinaryReader]::new($stream)
    try {
        $header = $reader.ReadBytes(44)
        if ($header.Length -ne 44 -or $header[11] -ne 9 -or $header[16] -ne 0 -or
            [Text.Encoding]::ASCII.GetString($header,20,7) -ne '4.7.2f1') {
            throw "Unsupported Unity asset header in $Path"
        }
        $offsetBytes = [byte[]]$header[12..15]
        [array]::Reverse($offsetBytes)
        $dataOffset = [BitConverter]::ToUInt32($offsetBytes,0)
        $objectCount = [BitConverter]::ToInt32($header,40)
        if ($objectCount -lt 1 -or $dataOffset -gt $stream.Length -or
            (44L + 20L * $objectCount) -gt $dataOffset) {
            throw "Invalid Unity object table in $Path"
        }
        for ($i = 0; $i -lt $objectCount; $i++) {
            $row = $reader.ReadBytes(20)
            if ([BitConverter]::ToInt32($row,0) -ne $ObjectId) { continue }
            if ([BitConverter]::ToUInt16($row,16) -ne $ClassId) {
                throw "Wrong class for object $ObjectId in $Path"
            }
            $start = [int64]$dataOffset + [BitConverter]::ToUInt32($row,4)
            $size = [BitConverter]::ToUInt32($row,8)
            if ($start + $size -gt $stream.Length) { throw "Invalid object $ObjectId in $Path" }
            $stream.Position = $start
            return ,$reader.ReadBytes($size)
        }
        throw "Missing Unity object $ObjectId in $Path"
    } finally {
        $reader.Dispose()
    }
}

$dataDir = Join-Path $GameDir 'PixelPiracy_Data'
# TranslationManager fields: mainFont, English, Japanese, Chinese. The last
# PPtr names the UIFont in sharedassets1. The game maps the name Chinese to it.
$manager = Read-AssetObject (Join-Path $dataDir 'level0') 4256 114
if ($manager.Length -ne 56 -or [BitConverter]::ToInt32($manager,16) -ne 171 -or
    [BitConverter]::ToInt32($manager,48) -ne 1) { throw 'Unexpected TranslationManager layout.' }
$fontId = [BitConverter]::ToInt32($manager,52)
$font = Read-AssetObject (Join-Path $dataDir 'sharedassets1.assets') $fontId 114
if ([BitConverter]::ToInt32($font,16) -ne 323 -or $font.Length -lt 80) {
    throw 'Unexpected UIFont layout.'
}
$nameSize = [BitConverter]::ToInt32($font,68)
if ($nameSize -lt 1 -or $nameSize -gt 64) { throw 'Invalid bitmap font name.' }
$fontName = [Text.Encoding]::UTF8.GetString($font,72,$nameSize)
$cursor = (72 + $nameSize + 3) -band -4
$glyphCount = [BitConverter]::ToInt32($font,$cursor)
$cursor += 4
if ($glyphCount -lt 1 -or $glyphCount -gt ($font.Length / 40)) { throw 'Invalid glyph count.' }
$sharedPath = Join-Path $dataDir 'sharedassets1.assets'
if ($VerifyFontLinks) {
    $mainFontId = [BitConverter]::ToInt32($manager,28)
    # Each UIFont ends in the two-int mReplacement PPtr, then a float mPixelSize.
    foreach ($id in 6674,6737,6738,6739) {
        $linked = Read-AssetObject $sharedPath $id 114
        if ([BitConverter]::ToInt32($linked,$linked.Length - 12) -ne 0 -or
            [BitConverter]::ToInt32($linked,$linked.Length - 8) -ne $mainFontId) {
            throw "Bitmap font $id does not link to the main font $mainFontId."
        }
    }
}
$glyphs = [Collections.Generic.HashSet[int]]::new()
for ($g = 0; $g -lt $glyphCount; $g++) {
    if ($cursor + 40 -gt $font.Length) { throw 'Truncated bitmap glyph.' }
    [void]$glyphs.Add([BitConverter]::ToInt32($font,$cursor))
    $kernCount = [BitConverter]::ToInt32($font,$cursor + 36)
    $cursor += 40 + 4 * $kernCount
    if ($kernCount -lt 0 -or $cursor -gt $font.Length) { throw 'Invalid glyph kerning.' }
}

$seen = [Collections.Generic.HashSet[int]]::new()
$missing = @{}
function Test-Text([string]$Value, [string]$Location) {
    for ($i = 0; $i -lt $Value.Length; $i++) {
        $code = [char]::ConvertToUtf32($Value,$i)
        if ($code -gt 65535) { $i++ }
        if ($code -lt 32) { continue }
        [void]$seen.Add($code)
        if (!$glyphs.Contains($code) -and !$missing.ContainsKey($code)) {
            $missing[$code] = $Location
        }
    }
}
foreach ($inputPath in $TextPaths) {
    $path = (Get-Item -LiteralPath $inputPath).FullName
    $name = [IO.Path]::GetFileName($path)
    switch ([IO.Path]::GetExtension($path)) {
        '.xml' {
            $doc = [Xml.XmlDocument]::new()
            $doc.XmlResolver = $null
            $doc.Load($path)
            $entries = $doc.SelectNodes('/StringFile/String')
            if ($entries.Count -eq 0) { throw "No language entries in $path" }
            foreach ($entry in $entries) { Test-Text $entry.InnerText "$name/$($entry.GetAttribute('Key'))" }
        }
        '.tsv' {
            $lineNumber = 0
            foreach ($line in [IO.File]::ReadLines($path)) {
                $lineNumber++
                $parts = $line.Split([char]9)
                if ($parts.Count -ge 2) { Test-Text $parts[-1] "$name/$lineNumber" }
            }
        }
        '.json' {
            $rows = ConvertFrom-Json ([IO.File]::ReadAllText($path))
            foreach ($row in $rows) {
                if ($row -isnot [array] -or $row.Count -lt 2 -or $row[-1] -isnot [string]) {
                    throw "Expected row arrays ending in translated text in $path"
                }
                Test-Text $row[-1] "$name/$($row[0])/$($row[1])"
            }
        }
        '.txt' { Test-Text ([IO.File]::ReadAllText($path)) $name }
        default { throw "Use XML, JSON rows, TSV, or TXT for the font check: $path" }
    }
}
if ($missing.Count -gt 0) {
    $details = foreach ($code in ($missing.Keys | Sort-Object)) {
        'U+{0:X4} {1} ({2})' -f $code, [char]::ConvertFromUtf32($code), $missing[$code]
    }
    throw ("Missing Chinese font glyphs: " + ($details -join ', '))
}
[pscustomobject]@{ Font = $fontName; FontGlyphs = $glyphCount; UniqueCharactersChecked = $seen.Count }
