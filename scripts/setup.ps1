param(
    [string]$Agents = "ask",
    [switch]$NoPrompt
)

try {
    $__utf8 = [System.Text.UTF8Encoding]::new($false)
    [Console]::InputEncoding = $__utf8
    [Console]::OutputEncoding = $__utf8
    $OutputEncoding = $__utf8
} catch {}

try {
    Add-Type -Namespace KConsole -Name Font -MemberDefinition @'
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct Info {
    public uint cbSize; public uint nFont; public short X; public short Y;
    public int FontFamily; public int FontWeight;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string FaceName;
}
[DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int n);
[DllImport("kernel32.dll")] public static extern bool GetCurrentConsoleFontEx(IntPtr h, bool max, ref Info f);
[DllImport("kernel32.dll")] public static extern bool SetCurrentConsoleFontEx(IntPtr h, bool max, ref Info f);
'@
    $__h = [KConsole.Font]::GetStdHandle(-11)
    $__f = New-Object KConsole.Font+Info
    $__f.cbSize = [Runtime.InteropServices.Marshal]::SizeOf($__f)
    if ([KConsole.Font]::GetCurrentConsoleFontEx($__h, $false, [ref]$__f) -and
        ((($__f.FontFamily -band 4) -eq 0) -or $__f.FaceName -in @('Terminal', 'Lucida Console'))) {
        $__f.FaceName = 'Consolas'; $__f.FontFamily = 54; $__f.FontWeight = 400
        $__f.X = 0; $__f.Y = [Math]::Max([int]$__f.Y, 16)
        [void][KConsole.Font]::SetCurrentConsoleFontEx($__h, $false, [ref]$__f)
    }
} catch {}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$RootDir = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $RootDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$RunMcp = Join-Path $RootDir "run_mcp.py"
$Interactive = -not $NoPrompt -and -not [Console]::IsInputRedirected

function Confirm-Step([string]$Question) {
    if (-not $Interactive) { return $false }
    $ans = Read-Host "[?] $Question (Y/n)"
    return ($ans -eq "" -or $ans -match '^[yYcC]')
}

function Test-PythonCandidate([string[]]$Cmd) {
    try {
        $exe = $Cmd[0]
        $rest = @()
        if ($Cmd.Count -gt 1) { $rest = $Cmd[1..($Cmd.Count - 1)] }
        $out = & $exe @rest -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path ([string]$out).Trim())) { return ([string]$out).Trim() }
    } catch {}
    return $null
}

function Find-Python {
    $candidates = @(
        @("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"),
        @("python"), @("python3")
    )
    foreach ($c in $candidates) {
        if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
        $found = Test-PythonCandidate $c
        if ($found) { return $found }
    }
    return $null
}

Write-Output "=============================================="
Write-Output "  Cài đặt Google Flow MCP"
Write-Output "  Thư mục: $RootDir"
Write-Output "=============================================="

# 1. Python
Write-Output ""
Write-Output "[*] Bước 1/5: Kiểm tra Python 3.11 trở lên..."
if (Test-Path $VenvPy) {
    Write-Output "[OK] Đã có môi trường ảo .venv, dùng lại."
} else {
    $BasePy = Find-Python
    if (-not $BasePy) {
        Write-Output "[!] Chưa có Python 3.11+ trên máy."
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Confirm-Step "Cài Python 3.12 bằng winget ngay bây giờ?")) {
            winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
            $BasePy = Find-Python
        }
        if (-not $BasePy) {
            Write-Output "[X] Không tìm thấy Python. Tải tại https://www.python.org/downloads/ (tích 'Add python.exe to PATH'), rồi chạy lại 1_CAI_DAT.bat."
            exit 1
        }
    }
    Write-Output "[OK] Python: $BasePy"
    Write-Output "[*] Tạo môi trường ảo .venv..."
    & $BasePy -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) {
        Write-Output "[X] Không tạo được .venv."
        exit 1
    }
}

# 2. Thư viện
Write-Output ""
Write-Output "[*] Bước 2/5: Cài thư viện Python (lần đầu mất 1-3 phút)..."
& $VenvPy -m pip install --disable-pip-version-check -q -r (Join-Path $RootDir "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    Write-Output "[X] Cài thư viện thất bại. Kiểm tra mạng rồi chạy lại 1_CAI_DAT.bat."
    exit 1
}
Write-Output "[OK] Đã cài thư viện."

# 3. Edge và FFmpeg
Write-Output ""
Write-Output "[*] Bước 3/5: Kiểm tra Microsoft Edge và FFmpeg..."
$EdgePaths = @(
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
)
if ($EdgePaths | Where-Object { Test-Path $_ }) {
    Write-Output "[OK] Có Microsoft Edge."
} else {
    Write-Output "[!] Không thấy Microsoft Edge. Cài Edge, hoặc dùng launch_flow_chrome.bat nếu máy có Chrome."
}
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
    Write-Output "[OK] Có FFmpeg."
} else {
    Write-Output "[!] Chưa có FFmpeg (chỉ cần khi ghép video hoàn chỉnh)."
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Confirm-Step "Cài FFmpeg bằng winget ngay bây giờ?")) {
        winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        Write-Output "[*] Mở cửa sổ mới để PATH nhận FFmpeg."
    }
}

# 4. Đăng ký vào agent
Write-Output ""
Write-Output "[*] Bước 4/5: Kết nối MCP vào các AI coding agent..."
$TemplatePath = Join-Path $RootDir "mcp_config_mau.json"
$template = @{ mcpServers = @{ "google-flow" = @{ command = $VenvPy; args = @($RunMcp) } } }
[System.IO.File]::WriteAllText($TemplatePath, ($template | ConvertTo-Json -Depth 5), [System.Text.UTF8Encoding]::new($false))
Write-Output "[+] Cấu hình mẫu cho Cursor, Claude Desktop... : $TemplatePath"

$wanted = $Agents.ToLower()
function Want-Agent([string]$Name, [string]$Label) {
    if ($wanted -eq "none") { return $false }
    if ($wanted -eq "all") { return $true }
    if ($wanted -ne "ask") { return ($wanted -split ',' | ForEach-Object { $_.Trim() }) -contains $Name }
    return (Confirm-Step "Kết nối Google Flow MCP vào $Label?")
}

if (Get-Command codex -ErrorAction SilentlyContinue) {
    if (Want-Agent "codex" "Codex") {
        codex mcp get google-flow *> $null
        if ($LASTEXITCODE -eq 0) { codex mcp remove google-flow *> $null }
        codex mcp add google-flow -- $VenvPy $RunMcp
        if ($LASTEXITCODE -eq 0) { Write-Output "[OK] Đã kết nối Codex." } else { Write-Output "[X] Kết nối Codex thất bại." }
    }
} else {
    Write-Output "[-] Không thấy Codex CLI, bỏ qua."
}

if (Get-Command claude -ErrorAction SilentlyContinue) {
    if (Want-Agent "claude" "Claude Code") {
        claude mcp get google-flow *> $null
        if ($LASTEXITCODE -eq 0) { claude mcp remove google-flow -s user *> $null }
        claude mcp add google-flow -s user -- $VenvPy $RunMcp
        if ($LASTEXITCODE -eq 0) { Write-Output "[OK] Đã kết nối Claude Code." } else { Write-Output "[X] Kết nối Claude Code thất bại." }
    }
} else {
    Write-Output "[-] Không thấy Claude Code CLI, bỏ qua."
}

if (Test-Path (Join-Path $env:USERPROFILE ".gemini")) {
    if (Want-Agent "antigravity" "Antigravity") {
        & $VenvPy (Join-Path $RootDir "scripts\install_antigravity_mcp.py") --python-exe $VenvPy
    }
} else {
    Write-Output "[-] Không thấy Antigravity, bỏ qua."
}

# 5. Kiểm tra
Write-Output ""
Write-Output "[*] Bước 5/5: Kiểm tra MCP server..."
& $VenvPy (Join-Path $RootDir "scripts\check_install.py")
$checkCode = $LASTEXITCODE

Write-Output ""
if ($checkCode -eq 0) {
    Write-Output "[OK] Cài đặt xong."
    Write-Output "     Tiếp theo: chạy 2_MO_EDGE_FLOW.bat, đăng nhập Google Flow trong cửa sổ Edge vừa mở,"
    Write-Output "     rồi khởi động lại agent (Codex / Claude Code / Antigravity) để nạp MCP google-flow."
}
exit $checkCode
