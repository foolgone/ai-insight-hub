param(
  [string]$BaseUrl = "https://bjwplus.dpdns.org:8443",
  [string]$ExpectedIp = ""
)

$ErrorActionPreference = "Stop"
$uri = [Uri]$BaseUrl
$hostName = $uri.Host
$port = $uri.Port
$failed = $false
$results = @()

function Add-Result {
  param([string]$Check, [bool]$Ok, [string]$Detail)
  $script:results += [PSCustomObject]@{
    Check  = $Check
    Status = if ($Ok) { "PASS" } else { "FAIL" }
    Detail = $Detail
  }
  if (-not $Ok) { $script:failed = $true }
}

# 1. Public DNS checks (223.5.5.5 & 1.1.1.1)
foreach ($dns in @("223.5.5.5", "1.1.1.1")) {
  try {
    $ans = Resolve-DnsName -Name $hostName -Type A -Server $dns -DnsOnly -ErrorAction Stop |
      Where-Object { $_.Type -eq "A" } |
      Select-Object -ExpandProperty IPAddress
    $joined = ($ans -join ",")
    if ($ExpectedIp) {
      Add-Result "DNS ($dns)" ($ans -contains $ExpectedIp) "resolved=$joined expected=$ExpectedIp"
    } else {
      Add-Result "DNS ($dns)" ([bool]$joined) "resolved=$joined"
    }
  } catch {
    Add-Result "DNS ($dns)" $false $_.Exception.Message
  }
}

# 2. HTTP -> HTTPS 301 redirect on same port
$httpUrl = "http://${hostName}:${port}/"
$httpHeaders = curl.exe -sS -I --max-time 10 $httpUrl 2>&1
$httpStatus = ($httpHeaders | Select-String "^HTTP/" | Select-Object -First 1).ToString()
$httpLoc = ($httpHeaders | Select-String "^Location:" | Select-Object -First 1).ToString()
$httpOk = ($httpStatus -match " 301 ") -and ($httpLoc -match "https://${hostName}:${port}/")
Add-Result "HTTP->HTTPS 301 ($port)" $httpOk "$httpStatus $httpLoc".Trim()

# 3. HTTPS route & API checks
$checks = @(
  @{ Name = "GET /"; Path = "/"; MustContain = "boot-splash" },
  @{ Name = "GET /login"; Path = "/login"; MustContain = "boot-splash" },
  @{ Name = "GET /register"; Path = "/register"; MustContain = "boot-splash" },
  @{ Name = "GET /forgot-password"; Path = "/forgot-password"; MustContain = "boot-splash" },
  @{ Name = "GET /api/v1/health"; Path = "/api/v1/health"; MustContain = '"healthy"' },
  @{ Name = "GET /api/v1/auth/oauth/providers"; Path = "/api/v1/auth/oauth/providers"; MustContain = '"providers"' }
)

foreach ($item in $checks) {
  $url = "$($BaseUrl.TrimEnd('/'))$($item.Path)"
  $tmpBody = [IO.Path]::GetTempFileName()
  try {
    $code = curl.exe -sS --max-time 15 -o $tmpBody -w "%{http_code}" $url 2>&1
    $body = Get-Content -Raw -Encoding UTF8 $tmpBody -ErrorAction SilentlyContinue
    $ok = ($code -eq "200") -and ($body -like "*$($item.MustContain)*")
    Add-Result $item.Name $ok "http=$code contains($($item.MustContain))=$($body -like "*$($item.MustContain)*")"
  } catch {
    Add-Result $item.Name $false $_.Exception.Message
  } finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $tmpBody
  }
}

$results | Format-Table -AutoSize
if ($failed) {
  Write-Error "External smoke check FAILED for $BaseUrl"
  exit 1
}
Write-Host "External smoke check PASSED for $BaseUrl" -ForegroundColor Green
