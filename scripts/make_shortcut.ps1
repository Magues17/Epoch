# Make (or remake) the "Epoch" shortcut on the desktop.
# Double-click starts the Epoch page with no console window and opens it in the browser;
# if it is already running, it just opens the browser.
#   powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1 [-Python C:\path\to\python.exe]
param([string]$Python = "")

$repo = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    # the first Python that has Streamlit installed
    foreach ($cmd in @("python", "py")) {
        try {
            $exe = & $cmd -c "import streamlit, sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { $Python = $exe.Trim(); break }
        } catch {}
    }
}
if (-not $Python) { throw "No Python with Streamlit found. Run: pip install streamlit, or pass -Python." }
$pythonw = Join-Path (Split-Path -Parent $Python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to $Python" }

$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Epoch.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = $pythonw
$s.Arguments = '"' + (Join-Path $repo "scripts\epoch_launcher.pyw") + '"'
$s.WorkingDirectory = $repo
$s.IconLocation = (Join-Path $repo "assets\epoch.ico") + ",0"
$s.Description = "Epoch: you vs high-rank League stats"
$s.Save()
Write-Output "Shortcut: $lnk -> $pythonw"
