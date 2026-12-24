# Собирает dist\ItogoSetup.exe — установщик для других людей.
# Личные настройки и записи в сборку не входят.
# -Access файл: вписать код доступа к посреднику. Такой установщик нельзя выкладывать в открытый доступ.
#   pwsh -File tools\installer\build.ps1 [-Work D:\itogo-build]
param([string]$Work = (Join-Path $env:TEMP 'itogo-build'), [string]$Dist, [string]$Access)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path (Join-Path $here '..\..')).Path
$app  = Join-Path $Work 'app'
$csc  = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$ico  = Join-Path $root 'tools\launcher\app.ico'
function Invoke-Checked([scriptblock]$cmd) { & $cmd; if ($LASTEXITCODE) { throw "команда завершилась с кодом $LASTEXITCODE" } }

if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
New-Item -ItemType Directory -Force $app | Out-Null

# 1. Python без лишнего
$base = & (Join-Path $root '.venv\Scripts\python.exe') -c "import sys; print(sys.base_prefix)"
Copy-Item -Recurse (Get-Item $base).FullName (Join-Path $app 'python')
$py = Join-Path $app 'python'
'include', 'libs', 'tcl', 'share', 'Scripts', 'Lib\test', 'Lib\idlelib', 'Lib\tkinter', 'Lib\turtledemo',
'Lib\ensurepip', 'Lib\site-packages', 'Lib\EXTERNALLY-MANAGED' | ForEach-Object {
    $p = Join-Path $py $_; if (Test-Path $p) { Remove-Item -Recurse -Force $p } }
Get-ChildItem (Join-Path $py 'DLLs') -Include '_tkinter*', 'tcl*', 'tk*' -Recurse | Remove-Item -Force
$site = Join-Path $py 'Lib\site-packages'

# 2. библиотеки ровно тех версий, что в uv.lock, без torch и тестов
Push-Location $root
try {
    $req = Join-Path $Work 'req.txt'
    Invoke-Checked { uv export --frozen --no-dev --no-emit-project --quiet -o $req }
    Invoke-Checked { uv pip install --quiet --python (Join-Path $py 'python.exe') --target $site --require-hashes -r $req }
    Invoke-Checked { uv pip install --quiet --python (Join-Path $py 'python.exe') --target (Join-Path $Work 'ff') --no-deps 'imageio-ffmpeg==0.6.0' }
    # 3. Только отслеживаемые исходники приложения.
    $sources = @(git -c core.quotepath=off ls-files transcriber)
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось прочитать список исходников' }
    foreach ($f in $sources + 'tools/launcher/app.ico') {
        $dst = Join-Path $app $f
        New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
        Copy-Item (Join-Path $root $f) $dst
    }
} finally { Pop-Location }
New-Item -ItemType Directory -Force (Join-Path $app 'ffmpeg') | Out-Null
Copy-Item (Get-ChildItem (Join-Path $Work 'ff\imageio_ffmpeg\binaries') -Filter 'ffmpeg*.exe')[0].FullName (Join-Path $app 'ffmpeg\ffmpeg.exe')
Copy-Item (Join-Path $here 'THIRD_PARTY.txt') $app
if ($Access) { Copy-Item $Access (Join-Path $app 'access.txt') }
Remove-Item -Recurse -Force (Join-Path $site 'bin') -ErrorAction SilentlyContinue
Get-ChildItem $app -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

# файлы из скачанного архива Windows помечает как «из интернета», и .NET отказывается
# грузить такие библиотеки; эта штатная настройка разрешает их для нашего Python
'<?xml version="1.0"?><configuration><runtime><loadFromRemoteSources enabled="true"/></runtime></configuration>' |
    Set-Content -Encoding utf8 (Join-Path $py 'pythonw.exe.config')

# 4. exe
$ref = '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll', '/reference:System.IO.Compression.dll',
       '/reference:System.IO.Compression.FileSystem.dll', '/reference:Microsoft.CSharp.dll', '/reference:System.Core.dll'
$opt = '/nologo', '/target:winexe', '/codepage:65001', '/optimize+', "/win32icon:$ico", "/win32manifest:$(Join-Path $here 'app.manifest')"
Invoke-Checked { & $csc /nologo /target:winexe /codepage:65001 /optimize+ "/win32icon:$ico" /reference:System.Windows.Forms.dll "/out:$(Join-Path $app 'Itogo.exe')" (Join-Path $root 'tools\launcher\Launcher.cs') }
Invoke-Checked { & $csc @opt @ref "/out:$(Join-Path $app 'Uninstall.exe')" (Join-Path $here 'Setup.cs') }

# 5. установщик с архивом внутри
$zip = Join-Path $Work 'payload.zip'
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($app, $zip, [IO.Compression.CompressionLevel]::SmallestSize, $false)
if (!$Dist) { $Dist = Join-Path $root 'dist' }
New-Item -ItemType Directory -Force $dist | Out-Null
$out = Join-Path $dist 'ItogoSetup.exe'
Invoke-Checked { & $csc @opt @ref "/resource:$zip,payload.zip" "/out:$out" (Join-Path $here 'Setup.cs') }
Invoke-Checked { powershell.exe -NoProfile -STA -File (Join-Path $here 'test-window.ps1') -Installer $out }
# 6. то же самое архивом, без установщика
$folder = Join-Path $Work 'zip\Itogo'
New-Item -ItemType Directory -Force $folder | Out-Null
Copy-Item -Recurse (Join-Path $app '*') $folder -Exclude 'Uninstall.exe'
Copy-Item (Join-Path $here 'README_ZIP.txt') (Join-Path $folder 'ПРОЧТИ.txt')
$zipOut = Join-Path $dist 'Itogo.zip'
if (Test-Path $zipOut) { Remove-Item $zipOut }
[IO.Compression.ZipFile]::CreateFromDirectory((Split-Path $folder), $zipOut, [IO.Compression.CompressionLevel]::SmallestSize, $false)
"архив: $zipOut, $([math]::Round((Get-Item $zipOut).Length / 1MB)) МБ"
"готово: $out, $([math]::Round((Get-Item $out).Length / 1MB)) МБ"
