param(
    [string]$SimHubPath = "",
    [string]$OutputPath = ""
)

$ErrorActionPreference = 'Stop'

function Resolve-SimHubPath([string]$requested) {
    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($requested)) { $candidates += $requested }
    if (-not [string]::IsNullOrWhiteSpace($env:SIMHUB_INSTALL_PATH)) { $candidates += $env:SIMHUB_INSTALL_PATH }
    if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} 'SimHub') }
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles 'SimHub') }
    foreach ($candidate in $candidates | Select-Object -Unique) {
        if (Test-Path -LiteralPath (Join-Path $candidate 'SimHub.Plugins.dll')) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    throw 'SimHub installation was not found. Pass -SimHubPath explicitly.'
}

$SimHubPath = Resolve-SimHubPath $SimHubPath
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $PSScriptRoot 'dist\WaveshareRaceDisplay.SimHubPlugin.dll'
}
$outputFolder = Split-Path -Parent $OutputPath
New-Item -ItemType Directory -Path $outputFolder -Force | Out-Null

$preview = Join-Path (Split-Path -Parent $PSScriptRoot) 'RaceDisplay.html'
if (!(Test-Path -LiteralPath $preview)) { throw 'Build RaceDisplay.html before the SimHub plugin.' }
$htmlPath=Join-Path $outputFolder 'WaveshareRaceDisplay.lvgl.html'
$sourceHtml=[IO.File]::ReadAllText($preview)
if (!$sourceHtml.Contains('<!-- SIMHUB_HOST -->')) { throw 'Unexpected SimHub preview layout version' }
[IO.File]::WriteAllText($htmlPath, $sourceHtml, [Text.UTF8Encoding]::new($false))
$fwRoot = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
if (-not (Test-Path -LiteralPath (Join-Path $fwRoot 'csc.exe'))) {
    $fwRoot = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319'
}
$compiler = Join-Path $fwRoot 'csc.exe'
$wpfDir = Join-Path $fwRoot 'WPF'
if (-not (Test-Path -LiteralPath $compiler)) {
    throw '.NET Framework C# compiler (csc.exe) was not found.'
}

$simHubRefs = @(
    'SimHub.Plugins.dll',
    'GameReaderCommon.dll',
    'SimHub.Logging.dll',
    'log4net.dll',
    'Newtonsoft.Json.dll'
)
foreach ($ref in $simHubRefs) {
    if (-not (Test-Path -LiteralPath (Join-Path $SimHubPath $ref))) {
        throw "Missing SimHub dependency: $ref"
    }
}

$sources = @(
    'src\PluginSettings.cs',
    'src\PitwallThemes.cs',
    'src\ThemePicker.cs',
    'src\TrackIdentity.cs',
    'src\CircuitLibrary.cs',
    'src\CircuitPicker.cs',
    'src\IbtTrace.cs',
    'src\LocalCircuitCache.cs',
    'src\TrackMapService.cs',
    'src\TelemetryMapper.cs',
    'src\BoardSerialTransport.cs',
    'src\PreviewHttpServer.cs',
    'src\TrackMonitor.cs',
    'src\SessionPanel.cs',
    'src\SettingsControl.cs',
    'src\WaveshareRaceDisplayPlugin.cs'
) | ForEach-Object { Join-Path $PSScriptRoot $_ }

$argsList = @(
    '/nologo',
    '/target:library',
    '/codepage:65001',
    ('/resource:' + (Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\iracing\pitwall-iracing.json.gz') + ',WaveshareRaceDisplay.iracing.json.gz'),
    ('/resource:' + $htmlPath + ',WaveshareRaceDisplay.lvgl.html'),
    ('/resource:' + (Join-Path $PSScriptRoot 'src\Pitwall.xaml') + ',WaveshareRaceDisplay.Pitwall.xaml'),
    ('/resource:' + (Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\themes.json') + ',WaveshareRaceDisplay.themes.json'),
    '/optimize+',
    '/warn:4',
    ('/out:' + $OutputPath),
    '/reference:System.dll',
    '/reference:System.Core.dll',
    '/reference:System.Management.dll',
    '/reference:System.Xaml.dll',
    ('/reference:' + (Join-Path $wpfDir 'WindowsBase.dll')),
    ('/reference:' + (Join-Path $wpfDir 'PresentationCore.dll')),
    ('/reference:' + (Join-Path $wpfDir 'PresentationFramework.dll'))
)
foreach ($ref in $simHubRefs) {
    $argsList += ('/reference:' + (Join-Path $SimHubPath $ref))
}
$themes = Get-Content -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\themes.json') -Encoding UTF8 -Raw | ConvertFrom-Json
foreach ($theme in $themes) {
    if ($theme.id -notmatch '^[a-z]+$') { throw 'Bad livery key' }
    $prefix = if ($theme.id -eq 'redbull') { '' } else { $theme.id+'-' }
    foreach ($role in 'timing','gaps','positions') {
        $file=$prefix+$role+'.png'
        $argsList += ('/resource:'+(Join-Path $PSScriptRoot ('assets\'+$file))+',WaveshareRaceDisplay.'+$file)
    }
}
$argsList += $sources

& $compiler @argsList
if ($LASTEXITCODE -ne 0) {
    throw "C# compilation failed with exit code $LASTEXITCODE"
}

$hash = Get-FileHash -Algorithm SHA256 -LiteralPath $OutputPath
$sumLine = $hash.Hash.ToLowerInvariant() + '  ' + (Split-Path -Leaf $OutputPath) + [Environment]::NewLine
$sumLine += (Get-FileHash -Algorithm SHA256 -LiteralPath $htmlPath).Hash.ToLowerInvariant() + '  WaveshareRaceDisplay.lvgl.html' + [Environment]::NewLine
[IO.File]::WriteAllText((Join-Path $outputFolder 'SHA256SUMS.txt'), $sumLine, (New-Object Text.UTF8Encoding($false)))
Write-Host "Built: $OutputPath"
Write-Host "SHA256: $($hash.Hash)"
