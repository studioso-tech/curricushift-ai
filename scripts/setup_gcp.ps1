<#
.SYNOPSIS
    CurricuShift AI — Google Cloud の初期セットアップ。

.DESCRIPTION
    必要な API を有効化し、Firestore データベースを作成する。
    冪等（何度実行しても安全）。

.EXAMPLE
    .\scripts\setup_gcp.ps1 -ProjectId my-project-id
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectId,

    [string]$Location = "us-central1",

    [string]$FirestoreLocation = "nam5"
)

$ErrorActionPreference = "Stop"

Write-Host "=== プロジェクト設定: $ProjectId ===" -ForegroundColor Cyan
gcloud config set project $ProjectId

Write-Host "=== API 有効化 ===" -ForegroundColor Cyan
$apis = @(
    "run.googleapis.com",              # Cloud Run
    "firestore.googleapis.com",        # Firestore
    "aiplatform.googleapis.com",       # Vertex AI（Gemini / Vector Search）
    "cloudbuild.googleapis.com",       # デプロイ用ビルド
    "artifactregistry.googleapis.com", # コンテナイメージ
    "storage.googleapis.com"           # 資料アップロード先
)
foreach ($api in $apis) {
    Write-Host "  - $api"
}
gcloud services enable @apis

Write-Host "=== Firestore データベース確認 ===" -ForegroundColor Cyan
$existing = gcloud firestore databases list --format="value(name)" 2>$null
if ([string]::IsNullOrWhiteSpace($existing)) {
    Write-Host "  既定データベースを作成します (location: $FirestoreLocation)"
    gcloud firestore databases create --location=$FirestoreLocation
} else {
    Write-Host "  既に存在します: $existing"
}

Write-Host ""
Write-Host "完了。次に .env を作成してください:" -ForegroundColor Green
Write-Host "  Copy-Item .env.example .env"
Write-Host "  # GOOGLE_CLOUD_PROJECT=$ProjectId"
