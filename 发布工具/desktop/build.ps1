param([string]$Package)
$ErrorActionPreference = 'Stop'
$version = '1.0.3537.50'
$hash = '5EA526BBD728ADDA0DA4D31219267E96460494A427E4894C4E09D9F320F4B9AA'
$cache = Join-Path $env:LOCALAPPDATA "YumingAudioWorkbenchPublisher/WebView2/$version"
$root = (Get-Item $PSScriptRoot).Parent.Parent.FullName
$dest = Join-Path $root 'workbench/desktop'
New-Item -ItemType Directory -Force $cache,$dest | Out-Null
if (!$Package) {
    $Package = Join-Path $cache 'sdk.zip'
    if (!(Test-Path -LiteralPath $Package)) {
        Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg" -OutFile $Package
    }
}
if ((Get-FileHash $Package).Hash -ne $hash) { throw 'WebView2 SDK checksum mismatch' }
Expand-Archive -LiteralPath $Package -DestinationPath $cache -Force
$core = Join-Path $dest 'Microsoft.Web.WebView2.Core.dll'
$forms = Join-Path $dest 'Microsoft.Web.WebView2.WinForms.dll'
Copy-Item "$cache/lib/net462/Microsoft.Web.WebView2.Core.dll" $core -Force
Copy-Item "$cache/lib/net462/Microsoft.Web.WebView2.WinForms.dll" $forms -Force
Copy-Item "$cache/runtimes/win-x64/native/WebView2Loader.dll" $dest -Force
Copy-Item "$cache/LICENSE.txt" "$dest/WebView2-LICENSE.txt" -Force
Copy-Item "$cache/NOTICE.txt" "$dest/WebView2-NOTICE.txt" -Force
$csc = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
$cs = (Resolve-Path (Join-Path $PSScriptRoot 'AudioWorkbench.cs')).ProviderPath
& $csc /nologo /utf8output /target:winexe /platform:x64 /optimize+ /codepage:65001 "/win32icon:$dest\audio.ico" "/out:$dest\AudioWorkbench.exe" "/r:$core" "/r:$forms" /r:System.Windows.Forms.dll /r:System.Drawing.dll $cs
if ($LASTEXITCODE) { throw 'Desktop window build failed' }
