param(
    [string]$SimHubPath = (Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'SimHub'),
    [string]$IbtFolder = '',
    [switch]$UseLocalMaps,
    [string]$OutputPath = (Join-Path $env:TEMP ('race-simhub-test-'+[guid]::NewGuid().ToString('N')))
)
$ErrorActionPreference='Stop'
$pluginDir=Split-Path -Parent $PSScriptRoot
$fwRoot=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler=Join-Path $fwRoot 'csc.exe'
$testExe=Join-Path $OutputPath 'PluginTests.exe'
$packets=Join-Path $OutputPath 'generated_packets.txt'
New-Item -ItemType Directory -Force -Path $OutputPath | Out-Null
$dataRoot=$SimHubPath
if (-not $UseLocalMaps) {
    $dataRoot=Join-Path $OutputPath 'empty-profile'
    New-Item -ItemType Directory -Force -Path $dataRoot | Out-Null
}
$common=@('/nologo','/target:exe','/optimize+','/warn:4','/codepage:65001','/reference:System.dll','/reference:System.Core.dll','/reference:System.Xaml.dll')
foreach ($assembly in 'PresentationFramework','PresentationCore','WindowsBase') {
    $common+=('/reference:'+(Join-Path $fwRoot "WPF\$assembly.dll"))
}
foreach ($dep in 'SimHub.Plugins.dll','GameReaderCommon.dll','Newtonsoft.Json.dll','log4net.dll','SimHub.Logging.dll','WaveshareRaceDisplay.SimHubPlugin.dll'){
    $source=if($dep.StartsWith('Waveshare')){Join-Path $pluginDir "dist\$dep"}else{Join-Path $SimHubPath $dep}
    Copy-Item -LiteralPath $source -Destination $OutputPath -Force
    $common+=('/reference:'+(Join-Path $OutputPath $dep))
}
& $compiler @common ('/out:'+$testExe) (Join-Path $PSScriptRoot 'PluginTests.cs') (Join-Path $PSScriptRoot 'LocalCacheTests.cs')
if ($LASTEXITCODE) {throw 'Test compile failed'}
& $testExe $dataRoot $packets
if ($LASTEXITCODE) {throw 'Plugin tests failed'}
Write-Output "Local test artifacts are in $OutputPath"

$previewExe=Join-Path $OutputPath 'PreviewSmoke.exe'
& $compiler @common ('/out:'+$previewExe) (Join-Path $PSScriptRoot 'PreviewSmoke.cs')
if ($LASTEXITCODE) {throw 'Preview smoke compile failed'}
& $previewExe $dataRoot $OutputPath
if ($LASTEXITCODE) {throw 'Preview smoke test failed'}

$uiExe=Join-Path $OutputPath 'PitwallTests.exe'
& $compiler @common ('/out:'+$uiExe) (Join-Path $PSScriptRoot 'PitwallTests.cs')
if ($LASTEXITCODE) {throw 'UI test compile failed'}
& $uiExe $dataRoot $OutputPath $IbtFolder
if ($LASTEXITCODE) {throw 'Pitwall UI tests failed'}
