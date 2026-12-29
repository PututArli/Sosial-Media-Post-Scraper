param(
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $AppDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$ReqFile = Join-Path $AppDir "requirements.txt"

$PythonVersion = "3.13.5"
$MinMajor = 3
$MinMinor = 9

function Write-Info($msg) { Write-Host "[INFO] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[OK]   $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "[!]    $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "[ERR]  $msg" -ForegroundColor Red }

function Invoke-QuietProcess {
    param(
        [string]$FilePath,
        [string[]]$Arguments
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $null = & $FilePath @Arguments 2>&1
        return $LASTEXITCODE
    } catch {
        return -1
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Test-PythonCandidate {
    param(
        [string]$Executable,
        [string[]]$PrefixArgs = @(),
        [switch]$RequireVenv
    )
    if ([string]::IsNullOrWhiteSpace($Executable)) { return $false }

    # Resolve full path if it is a command name; skip Microsoft Store alias stubs
    $resolved = $Executable
    if (-not (Test-Path -LiteralPath $Executable)) {
        $cmd = Get-Command $Executable -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $cmd) { return $false }
        $resolved = $cmd.Source
    }
    if ($resolved -like "*\WindowsApps\*") { return $false }

    $code = "import sys, ssl"
    if ($RequireVenv) { $code += ", venv" }
    $code += "; sys.exit(0 if sys.version_info >= ($MinMajor, $MinMinor) else 1)"

    $pyArgs = @()
    if ($PrefixArgs.Count -gt 0) { $pyArgs += $PrefixArgs }
    $pyArgs += @("-c", $code)

    return (Invoke-QuietProcess -FilePath $resolved -Arguments $pyArgs) -eq 0
}

function Find-SystemPython {
    # 1. Check Python Launcher (py -3)
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pyCmd -and (Test-PythonCandidate -Executable $pyCmd.Source -PrefixArgs @("-3") -RequireVenv)) {
        return @{ Exe = $pyCmd.Source; Args = @("-3") }
    }

    # 2. Check PATH (python, python3)
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and (Test-PythonCandidate -Executable $cmd.Source -RequireVenv)) {
            return @{ Exe = $cmd.Source; Args = @() }
        }
    }

    # 3. Scan standard Windows install directories (in case Python is installed without PATH)
    $searchRoots = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        $env:ProgramFiles,
        ${env:ProgramFiles(x86)},
        "C:\"
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

    $candidates = @()
    foreach ($root in $searchRoots) {
        $dirs = Get-ChildItem -LiteralPath $root -Directory -Filter "Python3*" -ErrorAction SilentlyContinue
        foreach ($d in $dirs) {
            $exe = Join-Path $d.FullName "python.exe"
            if (Test-Path -LiteralPath $exe) {
                $candidates += $exe
            }
        }
    }

    # Prefer newest Python version folder first
    $candidates = $candidates | Sort-Object -Descending -Unique
    foreach ($exe in $candidates) {
        if (Test-PythonCandidate -Executable $exe -RequireVenv) {
            return @{ Exe = $exe; Args = @() }
        }
    }

    return $null
}

function Get-PythonInstallerUrl {
    $arch = $env:PROCESSOR_ARCHITEW6432
    if ([string]::IsNullOrWhiteSpace($arch)) { $arch = $env:PROCESSOR_ARCHITECTURE }
    switch ($arch.ToUpperInvariant()) {
        "ARM64" { $suffix = "-arm64.exe" }
        "AMD64" { $suffix = "-amd64.exe" }
        default { $suffix = ".exe" }
    }
    return "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion$suffix"
}

function Install-PythonAuto {
    $url = Get-PythonInstallerUrl
    $installerPath = Join-Path $env:TEMP "python-$PythonVersion-setup.exe"

    Write-Warn "Python $MinMajor.$MinMinor+ tidak ditemukan di laptop ini."
    Write-Info "Mengunduh Python $PythonVersion resmi dari python.org..."

    try {
        if (Test-Path -LiteralPath $installerPath) {
            Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
        }

        $downloaded = $false
        $curl = Get-Command "curl.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($curl) {
            & $curl.Source -fL --retry 3 --connect-timeout 20 -o $installerPath $url
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $installerPath)) {
                $downloaded = $true
            }
        }

        if (-not $downloaded) {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $ProgressPreference = "SilentlyContinue"
            Invoke-WebRequest -Uri $url -OutFile $installerPath -UseBasicParsing -TimeoutSec 120
        }

        if (-not (Test-Path -LiteralPath $installerPath)) {
            throw "File installer tidak ditemukan setelah diunduh."
        }
        $size = (Get-Item -LiteralPath $installerPath).Length
        if ($size -lt 10MB) {
            throw "Ukuran file installer tidak valid ($size bytes). Cek koneksi internet."
        }

        Write-Info "Memasang Python $PythonVersion (tanpa perlu klik / admin, tunggu 1-2 menit)..."
        $installArgs = @(
            "/quiet",
            "InstallAllUsers=0",
            "InstallLauncherAllUsers=0",
            "PrependPath=1",
            "Include_pip=1",
            "Include_test=0",
            "Include_doc=0"
        )
        $proc = Start-Process -FilePath $installerPath -ArgumentList $installArgs -Wait -PassThru -ErrorAction Stop
        if ($proc.ExitCode -ne 0 -and $proc.ExitCode -ne 3010) {
            throw "Installer Python selesai dengan kode error $($proc.ExitCode)."
        }

        # Refresh PATH for current process
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        $machPath = [Environment]::GetEnvironmentVariable("Path", "Machine")
        $env:Path = "$userPath;$machPath"

        $found = Find-SystemPython
        if (-not $found) {
            throw "Python sudah dipasang, tetapi python.exe belum terdeteksi. Coba buka ulang run.bat."
        }
        Write-Ok "Python $PythonVersion berhasil dipasang."
        return $found
    } finally {
        if (Test-Path -LiteralPath $installerPath) {
            Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
        }
    }
}

function Test-SystemBrowser {
    $edgePaths = @()
    $chromePaths = @()
    foreach ($root in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, $env:LOCALAPPDATA)) {
        if (-not [string]::IsNullOrWhiteSpace($root)) {
            $edgePaths += (Join-Path $root "Microsoft\Edge\Application\msedge.exe")
            $chromePaths += (Join-Path $root "Google\Chrome\Application\chrome.exe")
        }
    }

    $browserPaths = @(
        @{ Name = "Microsoft Edge"; Paths = $edgePaths },
        @{ Name = "Google Chrome"; Paths = $chromePaths }
    )

    foreach ($b in $browserPaths) {
        foreach ($p in $b.Paths) {
            if ($p -and (Test-Path -LiteralPath $p)) {
                return $b.Name
            }
        }
    }
    return $null
}

try {
    Write-Info "Memeriksa environment aplikasi..."

    # Step 1: Check existing .venv
    $venvOk = (Test-Path -LiteralPath $VenvPython) -and (Test-PythonCandidate -Executable $VenvPython)

    if (-not $venvOk) {
        if ($CheckOnly) {
            $basePy = Find-SystemPython
            if (-not $basePy) {
                Write-Err "Python $MinMajor.$MinMinor+ tidak ditemukan (mode CheckOnly tidak melakukan instalasi)."
                exit 2
            }
            Write-Warn "Virtual environment (.venv) belum siap, tetapi Python ditemukan: $($basePy.Exe)"
            exit 3
        }

        if (Test-Path -LiteralPath $VenvDir) {
            Write-Warn "Folder .venv lama tidak cocok dengan laptop ini. Membuat ulang .venv..."
            Remove-Item -LiteralPath $VenvDir -Recurse -Force
        }

        # Step 2: Find or auto-install Python
        $basePy = Find-SystemPython
        if (-not $basePy) {
            $basePy = Install-PythonAuto
        } else {
            Write-Ok "Python ditemukan: $($basePy.Exe)"
        }

        # Step 3: Create .venv
        Write-Info "Membuat virtual environment (.venv)..."
        $venvArgs = @()
        if ($basePy.Args.Count -gt 0) { $venvArgs += $basePy.Args }
        $venvArgs += @("-m", "venv", $VenvDir)
        & $basePy.Exe @venvArgs
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython)) {
            throw "Gagal membuat virtual environment (.venv)."
        }
        Write-Ok "Virtual environment (.venv) siap."
    } else {
        Write-Ok "Virtual environment (.venv) aktif."
    }

    # Step 4: Ensure pip is available inside .venv
    if ((Invoke-QuietProcess -FilePath $VenvPython -Arguments @("-m", "pip", "--version")) -ne 0) {
        Write-Info "Menyiapkan pip di dalam .venv..."
        & $VenvPython -m ensurepip --upgrade
        if ($LASTEXITCODE -ne 0) {
            throw "Gagal menyiapkan pip di dalam .venv."
        }
    }

    # Step 5: Check & install required Python packages
    $depsOk = (Invoke-QuietProcess -FilePath $VenvPython -Arguments @("-c", "import playwright, openpyxl")) -eq 0
    if (-not $depsOk) {
        if ($CheckOnly) {
            Write-Err "Library playwright/openpyxl belum terpasang (mode CheckOnly)."
            exit 3
        }
        Write-Info "Memasang library yang dibutuhkan (playwright, openpyxl)..."
        if (Test-Path -LiteralPath $ReqFile) {
            & $VenvPython -m pip install --disable-pip-version-check -r $ReqFile
        } else {
            & $VenvPython -m pip install --disable-pip-version-check playwright openpyxl
        }
        if ($LASTEXITCODE -ne 0) {
            throw "Gagal memasang library Python. Cek koneksi internet lalu coba lagi."
        }

        $depsOk = (Invoke-QuietProcess -FilePath $VenvPython -Arguments @("-c", "import playwright, openpyxl")) -eq 0
        if (-not $depsOk) {
            throw "Library sudah dipasang tetapi belum bisa di-import."
        }
        Write-Ok "Library Python berhasil dipasang."
    } else {
        Write-Ok "Library Python (playwright, openpyxl) siap."
    }

    # Step 6: Check browser availability (Edge / Chrome / Playwright Chromium)
    $browserName = Test-SystemBrowser
    if ($browserName) {
        Write-Ok "Browser siap ($browserName)."
    } else {
        Write-Warn "Microsoft Edge dan Google Chrome tidak ditemukan."
        if ($CheckOnly) {
            Write-Warn "Playwright Chromium akan diunduh saat instalasi normal."
        } else {
            Write-Info "Mengunduh browser Chromium untuk Playwright (~300 MB, cukup sekali)..."
            & $VenvPython -m playwright install chromium
            if ($LASTEXITCODE -ne 0) {
                throw "Gagal mengunduh Chromium. Cek koneksi internet atau pasang Microsoft Edge / Google Chrome."
            }
            Write-Ok "Browser Chromium siap."
        }
    }

    exit 0
} catch {
    Write-Err $_.Exception.Message
    Write-Host ""
    Write-Host "Tips: Pastikan laptop terhubung ke internet lalu klik dua kali run.bat lagi." -ForegroundColor Yellow
    exit 1
}
