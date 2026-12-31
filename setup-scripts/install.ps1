# Sets up this PC for Claude Code with Joro, Einherjar, Munnin and Hermod, or updates it. In PowerShell:
#
#   irm https://github.com/alvseek/agent-memory-environment/releases/latest/download/install.ps1 | iex
#
# It gets uv and Python when they are missing, then this release of Joro, and starts setup_joro.py in it,
# which does the rest and says what it did. With options, for example only to look:
#
#   & ([scriptblock]::Create((irm https://github.com/alvseek/agent-memory-environment/releases/latest/download/install.ps1))) status
#
# build_joro_release.py fills in the version, and the checksum of the archive that belongs to it.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'   # the progress bar makes downloads many times slower
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $version = '@VERSION@'
    $sha256 = '@SHA256@'
    # Another place for the archive is only for trying a release before it is published.
    $from = if ($env:JORO_RELEASE_FROM) { $env:JORO_RELEASE_FROM } else { "https://github.com/alvseek/agent-memory-environment/releases/download/v$version" }

    $programs = Join-Path $env:USERPROFILE '.local\bin'
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        if (-not (Test-Path "$programs\uv.exe")) {
            Write-Host 'Getting uv, which brings Python ...'
            powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex' | Out-Host
        }
        $env:Path = "$programs;$env:Path"
    }
    # Joro goes on using this Python, so it has to be one that stays.
    function Find-Python {
        $ErrorActionPreference = 'Continue'   # what a program writes to its error output is no error here
        uv python find --no-project --system '>=3.12' 2>$null
    }
    function Install-Python {
        $ErrorActionPreference = 'Continue'
        uv python install 3.12 | Out-Host
    }
    $python = Find-Python
    if (-not $python) {
        Install-Python
        $python = Find-Python
    }
    if (-not $python) { throw 'Python could not be installed' }

    $folder = Join-Path ([IO.Path]::GetTempPath()) "joro-$version-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory $folder | Out-Null
    try {
        Write-Host "Getting Joro $version ..."
        $archive = Join-Path $folder 'joro.zip'
        Invoke-WebRequest -UseBasicParsing -Uri "$from/joro-$version.zip" -OutFile $archive
        if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $sha256) { throw 'The archive is not the expected one; nothing was installed' }
        Expand-Archive $archive $folder
        $ErrorActionPreference = 'Continue'
        & $python (Join-Path $folder "joro-$version\setup-scripts\setup_joro.py") @args
    }
    finally { Remove-Item $folder -Recurse -Force -ErrorAction SilentlyContinue }
} @args
