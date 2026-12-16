@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "VENV=.venv\Scripts\python.exe"
set "CHECK=import sys,venv,sqlite3,ensurepip;sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,14)))"

if exist "%VENV%" (
    "%VENV%" -I -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 goto dependencies
)
call :locate
if defined PYTHON_EXE goto create
echo Python 3.11-3.14 was not found. Installing Python 3.13 for the current user...
where winget >nul 2>&1
if not errorlevel 1 (
    winget install --id Python.Python.3.13 --exact --source winget --scope user --silent --accept-source-agreements --accept-package-agreements
    call :locate
    if defined PYTHON_EXE goto create
)
echo Trying the signed installer from python.org...
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $file=Join-Path $env:TEMP ('python-'+[guid]::NewGuid()+'.exe'); try { $arch=if([Environment]::Is64BitOperatingSystem){'-amd64'}else{''}; Invoke-WebRequest -UseBasicParsing -Uri ('https://www.python.org/ftp/python/3.13.12/python-3.13.12'+$arch+'.exe') -OutFile $file; $sig=Get-AuthenticodeSignature -FilePath $file; if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'CN=Python Software Foundation(,|$)'){throw 'Invalid Python installer signature'}; $p=Start-Process -FilePath $file -ArgumentList '/quiet InstallAllUsers=0 Include_pip=1 Include_test=0 Include_launcher=0 PrependPath=0' -Wait -PassThru; if($p.ExitCode -ne 0){throw 'Python setup failed'} } finally { if(Test-Path $file){Remove-Item -LiteralPath $file} }"
if errorlevel 1 goto failed
call :locate
if not defined PYTHON_EXE goto failed

:create
echo Creating a project virtual environment...
"%PYTHON_EXE%" -I -m venv .venv
if errorlevel 1 goto failed

:dependencies
"%VENV%" -m pip --version >nul 2>&1
if errorlevel 1 (
    "%VENV%" -m ensurepip --upgrade
    if errorlevel 1 goto failed
)
"%VENV%" -m pip install --disable-pip-version-check --no-input -r requirements.txt
if errorlevel 1 goto failed
"%VENV%" -m pip check
if errorlevel 1 goto failed
"%VENV%" -c "import flask,sqlite3,tzdata;from zoneinfo import ZoneInfo;ZoneInfo('Europe/Moscow')"
if errorlevel 1 goto failed
echo Starting the clinic. Keep this window open. Press Ctrl+C to stop.
"%VENV%" app.py --open
if errorlevel 1 goto failed
popd
exit /b 0

:locate
set "PYTHON_EXE="
for %%V in (313 312 314 311) do (
    if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" (
        "%LocalAppData%\Programs\Python\Python%%V\python.exe" -I -c "%CHECK%" >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python%%V\python.exe"
            exit /b 0
        )
    )
)
for %%V in (3.13 3.12 3.14 3.11) do (
    for /f "delims=" %%P in ('py -%%V -I -c "import sys,venv,sqlite3,ensurepip;print(sys.executable)" 2^>nul') do set "PYTHON_EXE=%%P"
    if defined PYTHON_EXE exit /b 0
)
python -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 for /f "delims=" %%P in ('python -I -c "import sys;print(sys.executable)"') do set "PYTHON_EXE=%%P"
exit /b 0

:failed
echo Setup or startup failed. See the message above. Check Internet access and folder permissions.
popd
pause
exit /b 1
