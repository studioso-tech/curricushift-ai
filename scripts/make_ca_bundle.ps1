<#
.SYNOPSIS
    ローカル開発用の CA バンドルを生成する。

.DESCRIPTION
    開発機で TLS 傍受を行っているアンチウイルス（Norton 等）のルート証明書を
    Windows 証明書ストアから取り出し、certifi のバンドルに追記した
    certs/ca-bundle-with-norton.pem を生成する。

    gRPC（Firestore）は BoringSSL の独自ストアを使うため、このバンドルを
    GRPC_DEFAULT_SSL_ROOTS_FILE_PATH で明示的に渡す必要がある。
    詳細は app/local_tls.py を参照。

    certs/ は環境依存のため .gitignore 済み。クローン直後に一度実行すること。

.EXAMPLE
    .\scripts\make_ca_bundle.ps1
#>

param(
    [string]$IssuerPattern = "Norton"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "仮想環境が見つかりません: $python  先に python -m venv .venv を実行してください。"
}

$cert = Get-ChildItem Cert:\LocalMachine\Root |
    Where-Object { $_.Subject -match $IssuerPattern } |
    Select-Object -First 1

if (-not $cert) {
    Write-Host "「$IssuerPattern」に一致するルート証明書は見つかりませんでした。" -ForegroundColor Yellow
    Write-Host "TLS 傍受が無い環境と判断し、バンドル生成をスキップします。" -ForegroundColor Yellow
    exit 0
}

Write-Host "検出: $($cert.Subject)" -ForegroundColor Cyan

$certsDir = Join-Path $root "certs"
New-Item -ItemType Directory -Path $certsDir -Force | Out-Null

$b64 = [Convert]::ToBase64String($cert.RawData, 'InsertLineBreaks')
$pem = "-----BEGIN CERTIFICATE-----`n$b64`n-----END CERTIFICATE-----"

$base = & $python -c "import certifi;print(certifi.where())"
$bundle = Join-Path $certsDir "ca-bundle-with-norton.pem"

(Get-Content $base -Raw) + "`n# Local TLS inspection root CA`n" + $pem + "`n" |
    Set-Content $bundle -Encoding ascii

$n = (Select-String -Path $bundle -Pattern "BEGIN CERTIFICATE" -AllMatches).Matches.Count
Write-Host "生成完了: $bundle ($n 証明書)" -ForegroundColor Green
