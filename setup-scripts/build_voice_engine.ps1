<#
Builds the speech engine of joro-voice from source and puts it in place:

    powershell -ExecutionPolicy Bypass -File setup-scripts/build_voice_engine.ps1

whisper.cpp 1.9.6 with Vulkan, because there is no official Windows build with it, and the
model large-v3-turbo q5. It needs Git and Visual Studio's C++ build tools with CMake, about
4 GB of free space, and downloads about 900 MB. Nothing is installed in Windows: the Vulkan
SDK is only unpacked into the work folder.

Everything that is downloaded is pinned: the source by its Git commit, the other two by their
SHA-256. A file that does not match is refused. To move to a newer version, change these pins.

  -Folder  where the engine goes. An engine that is there is replaced once the new one answers.
  -Work    where it is built. Downloads that are there already and match are used again.
#>
param(
    [string]$Folder = (Join-Path $env:LOCALAPPDATA 'Joro\voice\engine'),
    [string]$Work = (Join-Path $env:TEMP 'joro-voice-engine')
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar makes downloads many times slower
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Source = @{ Url = 'https://github.com/ggml-org/whisper.cpp'; Tag = 'v1.9.6'; Commit = '96ec4d9823e9d0211944172da35f9f29134af990' }
$Sdk = @{ Name = 'vulkansdk-windows-X64-1.4.370.0.exe'
    Url = 'https://sdk.lunarg.com/sdk/download/1.4.370.0/windows/vulkansdk-windows-X64-1.4.370.0.exe'
    Hash = '05b984f7279c82b5e4cee9db326ade1f759230fa07a37f5f1f486f158f3a4102' }
$Model = @{ Name = 'ggml-large-v3-turbo-q5_0.bin'
    Url = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin'
    Hash = '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2' }
$Programs = 'whisper-server.exe', 'whisper-cli.exe', 'whisper.dll', 'ggml.dll', 'ggml-base.dll', 'ggml-cpu.dll', 'ggml-vulkan.dll'

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    # Tools write progress to stderr, which must not count as a failure; their exit code does.
    $ErrorActionPreference = 'Continue'
    & $Command | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$What failed (code $LASTEXITCODE)" }
}

function Get-Pinned($File) {
    $path = Join-Path $Work $File.Name
    if ((Test-Path $path) -and (Get-FileHash $path -Algorithm SHA256).Hash -eq $File.Hash) { return $path }
    Write-Host "Downloading $($File.Name)"
    Invoke-WebRequest -UseBasicParsing -Uri $File.Url -OutFile "$path.part"
    $hash = (Get-FileHash "$path.part" -Algorithm SHA256).Hash
    if ($hash -ne $File.Hash) {
        Remove-Item "$path.part"
        throw "$($File.Name) is not the expected file (SHA-256 $hash); it was removed"
    }
    Move-Item "$path.part" $path -Force
    return $path
}

New-Item -ItemType Directory -Force $Work | Out-Null

# ---- tools
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git is needed' }
$where = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path $where)) { throw 'Visual Studio Build Tools with C++ are needed' }
$studio = & $where -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $studio) { throw 'Visual Studio Build Tools are there, but without the C++ tools' }
$cmake = Join-Path $studio 'Common7\IDE\CommonExtensions\Microsoft\CMake'
if (-not (Test-Path "$cmake\CMake\bin\cmake.exe")) { throw 'The CMake part of Visual Studio is needed' }

# ---- downloads
$checkout = Join-Path $Work 'source'
if (-not (Test-Path $checkout)) {
    Invoke-Checked 'git clone' { git -c advice.detachedHead=false clone --quiet --depth 1 --branch $Source.Tag $Source.Url $checkout }
}
$commit = git -C $checkout rev-parse HEAD
if ($commit -ne $Source.Commit) { throw "The source is at $commit and not at the expected $($Source.Commit)" }
if (git -C $checkout status --porcelain) { throw "The source in $checkout was changed; remove that folder and run this again" }
$modelFile = Get-Pinned $Model
$unpacked = Join-Path $Work 'sdk-1.4.370.0'
if (-not (Test-Path "$unpacked\Bin\glslc.exe")) {
    $installer = Get-Pinned $Sdk
    Write-Host 'Unpacking the Vulkan SDK'
    # copy_only: no registry, no environment variables, no administrator
    $done = Start-Process $installer -Wait -PassThru -WindowStyle Hidden -ArgumentList '--root', "`"$unpacked`"", '--accept-licenses', '--default-answer', '--confirm-command', 'install', 'copy_only=1'
    if ($done.ExitCode -ne 0 -or -not (Test-Path "$unpacked\Bin\glslc.exe")) { throw "The Vulkan SDK could not be unpacked (code $($done.ExitCode))" }
}

# ---- build
cmd /c "`"$studio\VC\Auxiliary\Build\vcvars64.bat`" >nul && set" | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') { Set-Item -Path "env:$($matches[1])" -Value $matches[2] }
}
$env:VULKAN_SDK = $unpacked
$env:Path = "$cmake\CMake\bin;$cmake\Ninja;$unpacked\Bin;$env:Path"
$build = Join-Path $Work 'build'
Invoke-Checked 'cmake' { cmake -G Ninja -S $checkout -B $build -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=ON }
$jobs = [Math]::Max(1, [int]([Environment]::ProcessorCount / 2))   # the PC stays usable
Invoke-Checked 'the build' { cmake --build $build -j $jobs }

# ---- put it in place, whole or not at all
$new = "$Folder.new"
if (Test-Path $new) { Remove-Item $new -Recurse -Force }
New-Item -ItemType Directory -Force $new | Out-Null
foreach ($name in $Programs) { Copy-Item (Join-Path $build "bin\$name") $new }
Copy-Item (Join-Path $checkout 'LICENSE') (Join-Path $new 'LICENSE-whisper.cpp.txt')
Copy-Item $modelFile $new
$ErrorActionPreference = 'Continue'
$said = & "$new\whisper-cli.exe" -m "$new\$($Model.Name)" -f "$checkout\samples\jfk.wav" -nt 2>$null
$ErrorActionPreference = 'Stop'
if ("$said" -notmatch 'ask not what your country can do for you') { throw "The new engine does not recognize the sample sentence; it was left in $new" }
if (Test-Path $Folder) {
    $old = "$Folder.old"
    if (Test-Path $old) { Remove-Item $old -Recurse -Force }
    try { Rename-Item $Folder $old } catch { throw "The engine in $Folder is in use. Switch voice off and run this again. The new one is in $new" }
    Rename-Item $new $Folder
    Remove-Item $old -Recurse -Force
}
else { Rename-Item $new $Folder }
Write-Host "The speech engine is in $Folder. The work folder $Work can be removed."
