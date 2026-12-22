param(
    [int]$Port = 9222,
    [string]$FlowUrl = "https://flow.google.com/",
    [string]$ProfileDir = "",
    [ValidateSet("edge", "chrome")]
    [string]$Browser = "edge",
    [switch]$CopySignInLink,
    [switch]$NoPrompt
)

try {
    $__utf8 = [System.Text.UTF8Encoding]::new($false)
    [Console]::InputEncoding = $__utf8
    [Console]::OutputEncoding = $__utf8
    $OutputEncoding = $__utf8
} catch {}

try {
    $csDef = @(
        "[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]"
        "public struct Info {"
        "    public uint cbSize; public uint nFont; public short X; public short Y;"
        "    public int FontFamily; public int FontWeight;"
        "    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string FaceName;"
        "}"
        '[DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int n);'
        '[DllImport("kernel32.dll")] public static extern bool GetCurrentConsoleFontEx(IntPtr h, bool max, ref Info f);'
        '[DllImport("kernel32.dll")] public static extern bool SetCurrentConsoleFontEx(IntPtr h, bool max, ref Info f);'
    ) -join "`n"
    Add-Type -Namespace KConsole -Name Font -MemberDefinition $csDef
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

$RootDir = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($ProfileDir)) {
    $subProfile = if ($Browser -eq "chrome") { "data\chrome_profile" } else { "data\edge_profile" }
    $ProfileDir = Join-Path $RootDir $subProfile
}
if (-not (Test-Path $ProfileDir)) {
    New-Item -ItemType Directory -Path $ProfileDir -Force | Out-Null
}

$SignInTarget = if ($FlowUrl -match 'labs\.google/fx/tools/flow') { "https://flow.google.com/" } else { $FlowUrl }
$SignInUrl = "https://accounts.google.com/ServiceLogin?continue=$([uri]::EscapeDataString($SignInTarget))"

function Show-SignInHandoff {
    param([bool]$AutoCopy)
    Write-Output ""
    Write-Output "[*] Link Sign-In Google Flow:"
    Write-Output "    $SignInUrl"
    if ($AutoCopy) {
        try {
            Set-Clipboard -Value $SignInUrl
            Write-Output "[OK] Đã copy link Sign-In vào clipboard."
        } catch {
            Write-Output "[!] Không ghi được vào clipboard: $($_.Exception.Message)"
        }
    }
    Write-Output "[*] Có thể dán link này sang trình duyệt bạn đã đăng nhập sẵn, rồi:"
    Write-Output "    1) Gọi flow_connect_cdp nếu trình duyệt đó mở CDP (--remote-debugging-port), hoặc"
    Write-Output "    2) Xuất cookie JSON của Google Flow và gọi flow_import_session để nạp phiên vào MCP."
}

$CdpEndpoint = "http://127.0.0.1:$Port/json/version"
$AlreadyRunning = $false
try {
    $existing = Invoke-RestMethod -Uri $CdpEndpoint -TimeoutSec 2 -ErrorAction Stop
    Write-Output "[OK] Trình duyệt CDP đang chạy sẵn tại cổng $Port ($($existing.Browser))."
    Write-Output "[*] URL Google Flow: $FlowUrl"
    $AlreadyRunning = $true
} catch {}

if (-not $AlreadyRunning) {
    if ($Browser -eq "edge") {
        $Candidates = @(
            "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
        )
    } else {
        $Candidates = @(
            "C:\Program Files\Google\Chrome\Application\chrome.exe",
            "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
        )
    }
    $BrowserExe = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $BrowserExe) {
        $cmdName = if ($Browser -eq "edge") { "msedge" } else { "chrome" }
        $cmdFound = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmdFound) { $BrowserExe = $cmdFound.Source }
    }

    if (-not $BrowserExe) {
        Write-Output "[X] Không tìm thấy trình duyệt $Browser trên máy."
        exit 1
    }

    Write-Output "[*] Đang khởi chạy $Browser CDP ở cổng $Port..."
    Write-Output "[*] Hồ sơ riêng: $ProfileDir"
    $BrowserArgs = @(
        "--remote-debugging-port=$Port",
        "--user-data-dir=`"$ProfileDir`"",
        "--no-first-run",
        "--no-default-browser-check",
        "`"$FlowUrl`""
    )
    Start-Process -FilePath $BrowserExe -ArgumentList $BrowserArgs | Out-Null

    $Ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $ver = Invoke-RestMethod -Uri $CdpEndpoint -TimeoutSec 2 -ErrorAction Stop
            Write-Output "[OK] Trình duyệt CDP đã sẵn sàng tại http://127.0.0.1:$Port ($($ver.Browser))."
            $Ready = $true
            break
        } catch {}
    }

    if (-not $Ready) {
        Write-Output "[!] Trình duyệt đã mở nhưng cổng CDP $Port chưa phản hồi. Hãy đóng các cửa sổ chạy ngầm dùng cùng hồ sơ rồi thử lại."
        exit 1
    }
}

Show-SignInHandoff -AutoCopy:$CopySignInLink.IsPresent

if (-not $NoPrompt -and -not $CopySignInLink -and -not [Console]::IsInputRedirected) {
    Write-Output ""
    $choice = Read-Host "[?] Nhập 'C' rồi Enter để copy link Sign-In vào clipboard, hoặc nhấn Enter để bỏ qua"
    if ($choice -match '^[cC]$') {
        try {
            Set-Clipboard -Value $SignInUrl
            Write-Output "[OK] Đã copy link Sign-In vào clipboard."
        } catch {
            Write-Output "[!] Không ghi được vào clipboard: $($_.Exception.Message)"
        }
    }
}
exit 0
