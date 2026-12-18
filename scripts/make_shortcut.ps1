# Make (or remake) the "Epoch" shortcut on the desktop, the way ARC starts:
#   .venv\Scripts\pythonw.exe -m epoch.desktop   (a window, no console)
#   powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
# First time only, make the venv:  python -m venv .venv; .venv\Scripts\python -m pip install PySide6
# -Web makes the old shortcut instead: start the Streamlit page on 127.0.0.1:8501 and open the browser.
param([switch]$Web, [string]$Python = "")

$repo = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Epoch.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)

if ($Web) {
    if (-not $Python) {
        # the first Python that has Streamlit installed
        foreach ($cmd in @((Join-Path $repo ".venv\Scripts\python.exe"), "python", "py")) {
            try {
                $exe = & $cmd -c "import streamlit, sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $exe) { $Python = $exe.Trim(); break }
            } catch {}
        }
    }
    if (-not $Python) { throw "No Python with Streamlit found. Run: pip install streamlit, or pass -Python." }
    $pythonw = Join-Path (Split-Path -Parent $Python) "pythonw.exe"
    $s.Arguments = '"' + (Join-Path $repo "scripts\epoch_launcher.pyw") + '"'
    $s.Description = "Epoch: you vs high-rank League stats (web page)"
} else {
    $pythonw = Join-Path $repo ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path $pythonw)) { throw "No .venv yet. Run: python -m venv .venv; .venv\Scripts\python -m pip install PySide6" }
    & (Join-Path $repo ".venv\Scripts\python.exe") -c "import PySide6" 2>$null
    if ($LASTEXITCODE -ne 0) { throw "PySide6 is not in .venv. Run: .venv\Scripts\python -m pip install PySide6" }
    $s.Arguments = "-m epoch.desktop"
    $s.Description = "Epoch: you vs high-rank League stats"
}
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found: $pythonw" }
$s.TargetPath = $pythonw
$s.WorkingDirectory = $repo
$s.IconLocation = (Join-Path $repo "assets\epoch.ico") + ",0"
$s.Save()
Write-Output "Shortcut: $lnk -> $pythonw $($s.Arguments)"
