# VM の暗号化済みバックアップを手元の PC に写す（Windows のタスク スケジューラから毎日動かす）。
# 接続先は引数で渡す（公開リポジトリなので書かない）。平文のファイルは写さない。
param(
  [Parameter(Mandatory)][string]$Server,
  [string]$Key = "$env:USERPROFILE\.ssh\oracle_kadai_pwa",
  [string]$Dest = "$env:USERPROFILE\kadai-backup",
  [string]$RemoteDir = 'kadai-pwa/backups',
  [int]$KeepDays = 30
)
$ErrorActionPreference = 'Stop'
$log = Join-Path $Dest 'pull.log'
function Write-Log([string]$Text) {
  $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Text
  Add-Content -Path $log -Value $line -Encoding UTF8
  Write-Output $line
}
New-Item -ItemType Directory -Force $Dest | Out-Null
try {
  $opt = @('-i', $Key, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20')
  # 名前と中身の照合用の値を、いっしょに受け取る
  $list = & ssh.exe @opt $Server "cd $RemoteDir && sha256sum *.enc"
  if ($LASTEXITCODE -ne 0 -or -not $list) { throw 'VM の一覧を取れない' }
  $new = 0
  foreach ($row in $list) {
    if ($row -notmatch '^([0-9a-f]{64})\s+\*?((?:app|env)-[0-9]{8}-[0-9]{6}\.(?:db\.gz|bak)\.enc)$') { continue }
    $hash = $Matches[1]; $name = $Matches[2]
    $to = Join-Path $Dest $name
    if (Test-Path $to) { continue }
    & scp.exe @opt -q "${Server}:$RemoteDir/$name" "$to.part"
    if ($LASTEXITCODE -ne 0) { throw "$name を写せない" }
    if ((Get-FileHash "$to.part" -Algorithm SHA256).Hash -ne $hash) { throw "$name の中身が合わない" }
    Move-Item "$to.part" $to
    # 日付は写した日ではなく、取った日にする（古いものを消す判断に使う）
    $d = [datetime]::ParseExact($name.Substring(4, 15), 'yyyyMMdd-HHmmss', $null)
    (Get-Item $to).LastWriteTime = [datetime]::SpecifyKind($d, 'Utc').ToLocalTime()
    $new++
  }
  $all = @(Get-ChildItem $Dest -Filter 'app-*.db.gz.enc' | Sort-Object LastWriteTime)
  # 新しいものが7組以上ある時だけ、古いものを消す（VM が止まっていても、最後の分は残す）
  $limit = (Get-Date).AddDays(-$KeepDays)
  if (@($all | Where-Object LastWriteTime -ge $limit).Count -ge 7) {
    Get-ChildItem $Dest -Filter '*.enc' | Where-Object LastWriteTime -lt $limit | Remove-Item
  }
  if (-not $all -or $all[-1].LastWriteTime -lt (Get-Date).AddDays(-2)) { throw '2日以内のバックアップがない' }
  Write-Log "成功: 新しく $new 件。いちばん新しいもの $($all[-1].Name)"
} catch {
  Write-Log "失敗: $_"
  exit 1
}
