# Собирает Transcribator.exe и ставит ярлыки: рабочий стол, меню «Пуск»,
# автозапуск при входе в Windows. Повторный запуск безопасен — всё перезаписывается.
#   pwsh -File tools\launcher\install.ps1             # всё
#   pwsh -File tools\launcher\install.ps1 -NoAutostart
param([switch]$NoAutostart)
$ErrorActionPreference = 'Stop'

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Resolve-Path (Join-Path $here '..\..')
$exe  = Join-Path $root 'Transcribator.exe'
$ico  = Join-Path $here 'app.ico'
$name = 'Itogo'          # как NAME в transcriberrand.py
$old  = 'Транскрибатор', 'Итого'  # прежние имена: их ярлыки заменяем

# 1. иконка
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $here 'make_icon.py') | Out-Null

# 2. exe: компилятор C# входит в .NET Framework, который есть в каждой Windows 10/11
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { throw "Не найден компилятор C#: $csc" }
& $csc /nologo /target:winexe /codepage:65001 /optimize+ `
    /reference:System.Windows.Forms.dll `
    "/win32icon:$ico" "/out:$exe" (Join-Path $here 'Launcher.cs')
if ($LASTEXITCODE -ne 0) { throw "csc завершился с кодом $LASTEXITCODE" }

# 3. ярлыки
$shell = New-Object -ComObject WScript.Shell
function New-Shortcut([string]$folder) {
    New-Item -ItemType Directory -Force $folder | Out-Null
    $old | ForEach-Object { Remove-Item -ErrorAction SilentlyContinue (Join-Path $folder "$_.lnk") }
    $lnk = $shell.CreateShortcut((Join-Path $folder "$name.lnk"))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = "$root"
    $lnk.IconLocation = "$exe,0"
    $lnk.Description = 'Запись и транскрипция встреч'
    $lnk.Save()
    Write-Output "ярлык: $folder"
}
New-Shortcut ([Environment]::GetFolderPath('Desktop'))
New-Shortcut ([Environment]::GetFolderPath('Programs'))
$startup = [Environment]::GetFolderPath('Startup')
if ($NoAutostart) {
    $old | ForEach-Object { Remove-Item -ErrorAction SilentlyContinue (Join-Path $startup "$_.lnk") }
    Remove-Item -ErrorAction SilentlyContinue (Join-Path $startup "$name.lnk")
} else {
    New-Shortcut $startup
}
Write-Output "готово: $exe"
