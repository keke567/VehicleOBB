$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $work = Join-Path $env:TEMP 'VehicleOBB-build'
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    $ico = Join-Path $work 'vehicle.ico'
    python -c "from PyQt5.QtWidgets import QApplication;from panel import icon; import sys; app=QApplication([]); assert icon('logo','#23c6b0').pixmap(64).save(sys.argv[1],'ICO')" $ico
    if ($LASTEXITCODE) { throw 'Icon export failed' }
    python -m PyInstaller --noconfirm --onefile --windowed --noupx --name VehicleOBB --icon $ico --distpath . --specpath $work --workpath $work --collect-all rasterio --exclude-module scipy --exclude-module pandas --exclude-module torch --exclude-module cv2 --exclude-module tkinter --exclude-module matplotlib --exclude-module IPython (Join-Path $PSScriptRoot 'vehicle_label.py')
    if ($LASTEXITCODE) { throw 'Build failed' }
    $app = Start-Process -FilePath (Join-Path $PSScriptRoot 'VehicleOBB.exe') -ArgumentList '--self-test' -WindowStyle Hidden -Wait -PassThru
    if ($app.ExitCode) { throw "Packaged self-test failed ($($app.ExitCode))" }
    Write-Output 'VehicleOBB.exe self-test passed'
} finally {
    Pop-Location
}
