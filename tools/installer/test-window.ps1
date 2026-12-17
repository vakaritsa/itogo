param([Parameter(Mandatory)][string]$Installer)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()
$assembly = [Reflection.Assembly]::LoadFile((Resolve-Path -LiteralPath $Installer).Path)
if ($assembly.GetManifestResourceNames() -notcontains 'payload.zip') { throw 'Missing setup payload' }
$form = [Activator]::CreateInstance($assembly.GetType('Setup+Window', $true), @([string]$env:TEMP))
try {
    if (!$form.AcceptButton) { throw 'Missing install button' }
    $image = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
    try { $form.DrawToBitmap($image, [Drawing.Rectangle]::new(0, 0, $image.Width, $image.Height)) }
    finally { $image.Dispose() }
} finally { $form.Dispose() }
Write-Output 'Installer window rendered successfully'
