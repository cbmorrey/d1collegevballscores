param(
    [int]$Port = 8080
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11 -bor [Net.SecurityProtocolType]::Tls
$rootDir     = $PSScriptRoot
$publicDir   = Join-Path $rootDir "public"
$schoolsFile = Join-Path $rootDir "schools.json"

$userAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"

$global:scrapeCache     = @{}
$global:cacheTtlMinutes = 5

$mimeTypes = @{
    ".html"  = "text/html; charset=utf-8"
    ".css"   = "text/css; charset=utf-8"
    ".js"    = "application/javascript; charset=utf-8"
    ".json"  = "application/json; charset=utf-8"
    ".png"   = "image/png"
    ".jpg"   = "image/jpeg"
    ".jpeg"  = "image/jpeg"
    ".svg"   = "image/svg+xml"
    ".ico"   = "image/x-icon"
    ".woff2" = "font/woff2"
}

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  D1 Volleyball Scores Dashboard"          -ForegroundColor Cyan
Write-Host "  Starting on http://localhost:$Port"      -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# ==============================================================
# General Helpers
# ==============================================================

function Get-SchoolsDb {
    if (Test-Path $schoolsFile) {
        return ConvertFrom-Json (Get-Content $schoolsFile -Raw)
    }
    return [PSCustomObject]@{ schools = [PSCustomObject]@{} }
}

function Write-JsonResponse($context, $data, [int]$statusCode = 200) {
    $json  = $data | ConvertTo-Json -Depth 10 -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $context.Response.StatusCode      = $statusCode
    $context.Response.ContentType     = "application/json; charset=utf-8"
    $context.Response.ContentLength64 = $bytes.Length
    $context.Response.Headers.Add("Access-Control-Allow-Origin", "*")
    $context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
    $context.Response.OutputStream.Close()
}

function Write-ErrorResponse($context, [string]$message, [int]$statusCode = 500) {
    Write-JsonResponse $context @{ error = $message } $statusCode
}

# ==============================================================
# HTML / Date Utilities
# ==============================================================

function Strip-Html([string]$html) {
    [regex]::Replace($html, '<[^>]+>', '').Trim()
}

function Strip-Comments([string]$html) {
    [regex]::Replace($html, '<!--.*?-->', '', [System.Text.RegularExpressions.RegexOptions]::Singleline)
}

$monthMap = @{
    'Jan'=1;  'Jan.'=1;  'January'=1
    'Feb'=2;  'Feb.'=2;  'February'=2
    'Mar'=3;  'Mar.'=3;  'March'=3
    'Apr'=4;  'Apr.'=4;  'April'=4
    'May'=5
    'Jun'=6;  'Jun.'=6;  'June'=6
    'Jul'=7;  'Jul.'=7;  'July'=7
    'Aug'=8;  'Aug.'=8;  'August'=8
    'Sep'=9;  'Sep.'=9;  'Sept'=9; 'Sept.'=9; 'September'=9
    'Oct'=10; 'Oct.'=10; 'October'=10
    'Nov'=11; 'Nov.'=11; 'November'=11
    'Dec'=12; 'Dec.'=12; 'December'=12
}

function ConvertTo-GameDate([string]$dateStr, [string]$year) {
    if ($dateStr -match '([A-Za-z]+\.?)\s+(\d{1,2})') {
        $abbr  = $Matches[1]
        $day   = [int]$Matches[2]
        $month = $monthMap[$abbr]
        if ($month -and $day -ge 1 -and $day -le 31) {
            try { return [DateTime]::new([int]$year, $month, $day) } catch {}
        }
    }
    return $null
}

function Get-UrlOrigin([string]$url) {
    $uri = [System.Uri]$url
    return ($uri.Scheme + "://" + $uri.Host)
}

# ==============================================================
# Cached HTTP Fetcher
# ==============================================================

function Invoke-CachedGet([string]$url) {
    $now = [DateTime]::UtcNow
    if ($global:scrapeCache.ContainsKey($url)) {
        $entry = $global:scrapeCache[$url]
        if (($now - $entry.Timestamp).TotalMinutes -lt $global:cacheTtlMinutes) {
            Write-Host "  [CACHE] $url" -ForegroundColor DarkGray
            return $entry.Content
        }
    }
    Write-Host "  [FETCH] $url" -ForegroundColor DarkCyan
    $response = Invoke-WebRequest -Uri $url -UseBasicParsing -UserAgent $userAgent -TimeoutSec 20
    $content  = $response.Content
    $global:scrapeCache[$url] = @{ Content = $content; Timestamp = $now }
    return $content
}

# ==============================================================
# AVCA Poll Scraper
# ==============================================================

function Invoke-ScrapeAvca([string]$season, [string]$week) {
    $url  = "https://www.avca.org/polls-awards/polls/?_divisions=division-i-women&_season=$season&_weeks=$week"
    $html = Invoke-CachedGet $url

    # Extract poll title
    $pollTitle = ""
    if ($html -match '<h2[^>]*class="[^"]*dynamic-title[^"]*"[^>]*>(.*?)</h2>') {
        $pollTitle = Strip-Html $Matches[1]
    }
    Write-Host "  [AVCA] Poll title: $pollTitle" -ForegroundColor DarkGray

    # Compute week date range: poll releases on Monday after the covered week
    $weekStartDate = $null
    $weekEndDate   = $null

    if ($week -ne 'preseason' -and $pollTitle -match '([A-Za-z]+\.?)\s+(\d{1,2})') {
        $pollDate = ConvertTo-GameDate ($Matches[1] + " " + $Matches[2]) $season
        if ($pollDate) {
            $weekStartDate = $pollDate.AddDays(-7)
            $weekEndDate   = $pollDate.AddDays(-1)
        }
    }

    # The table has no class of its own; it lives inside a div.dynamic-poll
    $rankings = [System.Collections.Generic.List[object]]::new()
    $rOpts    = [System.Text.RegularExpressions.RegexOptions]::Singleline

    if (-not [regex]::IsMatch($html, 'class="dynamic-poll"', $rOpts)) {
        Write-Host "  [AVCA] WARNING: dynamic-poll div not found." -ForegroundColor Yellow
        return @{
            pollTitle     = $pollTitle
            weekStartDate = $null
            weekEndDate   = $null
            rankings      = @()
        }
    }

    # Match the first <table> inside the dynamic-poll div
    $divMatch   = [regex]::Match($html, '(?s)class="dynamic-poll">(.*?)</div>', $rOpts)
    $divHtml    = $divMatch.Groups[1].Value
    $tableMatch = [regex]::Match($divHtml, '(?s)<table[^>]*>(.*?)</table>', $rOpts)
    $tableHtml  = $tableMatch.Groups[1].Value
    $rows       = [regex]::Matches($tableHtml, '(?s)<tr[^>]*>(.*?)</tr>', $rOpts)

    foreach ($row in $rows) {
        $rowHtml = $row.Groups[1].Value
        if ($rowHtml -match '<th') { continue }

        $cells = [regex]::Matches($rowHtml, '(?s)<td[^>]*>(.*?)</td>', $rOpts)
        if ($cells.Count -lt 4) { continue }

        $rankStr = (Strip-Html $cells[0].Groups[1].Value) -replace '\s+', '' -replace '&nbsp;', ''
        if ($rankStr -notmatch '^\d+$') { continue }
        $rankInt = [int]$rankStr

        $teamRaw = (Strip-Html $cells[1].Groups[1].Value) -replace '\s+', ' '
        # Remove first-place vote annotation like [61] and conference like (ACC)
        $team    = ($teamRaw -replace '\s*\[\d+\]\s*', '' -replace '\s*\([^)]+\)\s*', '').Trim()

        $c2 = (Strip-Html $cells[2].Groups[1].Value) -replace '\s+', ''
        $c3 = (Strip-Html $cells[3].Groups[1].Value) -replace '\s+', ''

        $record = ""
        $points = 0
        if ($c2 -match '^\d+-\d+$') {
            $record = $c2
            # Points may be formatted with commas e.g. "1,525"
            [int]::TryParse(($c3 -replace ',', ''), [ref]$points) | Out-Null
        } else {
            [int]::TryParse(($c2 -replace ',', ''), [ref]$points) | Out-Null
            $record = $c3
        }

        $prevVal = $null
        if ($cells.Count -ge 5) {
            $prevStr = (Strip-Html $cells[4].Groups[1].Value) -replace '\s+', ''
            if ($prevStr -match '^\d+$') { $prevVal = [int]$prevStr }
        }

        $rankings.Add(@{
            rank   = $rankInt
            team   = $team
            record = $record
            points = $points
            prev   = $prevVal
        })
    }

    Write-Host "  [AVCA] Parsed $($rankings.Count) teams." -ForegroundColor DarkGray

    return @{
        pollTitle     = $pollTitle
        weekStartDate = if ($weekStartDate) { $weekStartDate.ToString("yyyy-MM-dd") } else { $null }
        weekEndDate   = if ($weekEndDate)   { $weekEndDate.ToString("yyyy-MM-dd") }   else { $null }
        rankings      = $rankings.ToArray()
    }
}

# ==============================================================
# Sidearm Sports Schedule Scraper
# ==============================================================

function Invoke-ScrapeSchedule([string]$scheduleUrl, [string]$season, [string]$startDate, [string]$endDate) {
    $html   = Invoke-CachedGet $scheduleUrl
    $origin = Get-UrlOrigin $scheduleUrl
    $rOpts  = [System.Text.RegularExpressions.RegexOptions]::Singleline

    $html = Strip-Comments $html

    $dtStart = $null
    $dtEnd   = $null
    if ($startDate) { try { $dtStart = [DateTime]::Parse($startDate) } catch {} }
    if ($endDate)   { try { $dtEnd   = [DateTime]::Parse($endDate)   } catch {} }

    $cardMarker = 'data-test-id="s-game-card-standard__root"'
    $segments   = $html -split [regex]::Escape($cardMarker)
    $games      = [System.Collections.Generic.List[object]]::new()

    foreach ($seg in ($segments | Select-Object -Skip 1)) {

        # Date
        $dateStr  = ""
        $gameDate = $null
        $dm = [regex]::Match($seg, 'data-test-id="s-game-card-standard__header-game-date-details"[^>]*>.*?<span[^>]*>([^<]+)</span>', $rOpts)
        if ($dm.Success) {
            $dateStr  = $dm.Groups[1].Value.Trim()
            $gameDate = ConvertTo-GameDate $dateStr $season
        }

        # Filter by date range
        if ($dtStart -and $dtEnd -and $gameDate) {
            if ($gameDate -lt $dtStart -or $gameDate -gt $dtEnd) { continue }
        }

        # Opponent
        $opponent = ""
        $om = [regex]::Match($seg, 'data-test-id="s-game-card-standard__header-team-opponent-link"[^>]*>\s*([^<]+)<', $rOpts)
        if ($om.Success) {
            $opponent = $om.Groups[1].Value.Trim()
        }
        if (-not $opponent) { continue }

        # Location
        $location = "Home"
        $sm = [regex]::Match($seg, '<span[^>]*class="[^"]*s-stamp__text[^"]*"[^>]*>\s*([^<]+?)\s*</span>', $rOpts)
        if ($sm.Success) {
            $stampText = $sm.Groups[1].Value.Trim().ToLower()
            if ($stampText -eq 'at')        { $location = "Away"    }
            elseif ($stampText -like 'vs*') { $location = "Neutral" }
        }

        # Result & Score
        $result = ""
        $score  = ""
        $scm = [regex]::Match($seg, 'data-test-id="s-game-card-standard__header-game-team-score"[^>]*>(.*?)(?=</span>)', $rOpts)
        if ($scm.Success) {
            $raw = Strip-Html $scm.Groups[1].Value
            $raw = ($raw -replace '\s+', ' ').Trim()
            if ($raw -match '^([WLwl]),?\s*(.+)$') {
                $result = $Matches[1].ToUpper()
                $score  = $Matches[2].Trim()
            }
        }

        # Box Score & Recap links
        $boxScoreUrl = ""
        $recapUrl    = ""
        $anchors     = [regex]::Matches($seg, '<a\s[^>]+>', $rOpts)
        foreach ($am in $anchors) {
            $tag = $am.Value
            if ($tag -match 's-game-card__content__button-icon-boxscore') {
                if ($tag -match 'href="([^"]+)"') {
                    $href = $Matches[1]
                    if ($href -notlike 'http*') { $href = $origin + $href }
                    $boxScoreUrl = $href
                }
            } elseif ($tag -match 's-game-card__content__button-icon-recap') {
                if ($tag -match 'href="([^"]+)"') {
                    $href = $Matches[1]
                    if ($href -notlike 'http*') { $href = $origin + $href }
                    $recapUrl = $href
                }
            }
        }

        $games.Add(@{
            date        = $dateStr
            dateIso     = if ($gameDate) { $gameDate.ToString("yyyy-MM-dd") } else { $null }
            opponent    = $opponent
            location    = $location
            result      = $result
            score       = $score
            boxScoreUrl = $boxScoreUrl
            recapUrl    = $recapUrl
        })
    }

    return $games.ToArray()
}

# ==============================================================
# API Handlers
# ==============================================================

function Handle-PollApi($context) {
    $qs     = $context.Request.QueryString
    $season = if ($qs["season"]) { $qs["season"] } else { "2025" }
    $week   = if ($qs["week"])   { $qs["week"]   } else { "final" }

    try {
        $scraped = Invoke-ScrapeAvca $season $week

        $dateRangeLabel = "N/A (Preseason)"
        if ($scraped.weekStartDate -and $scraped.weekEndDate) {
            $s = [DateTime]::Parse($scraped.weekStartDate)
            $e = [DateTime]::Parse($scraped.weekEndDate)
            $dateRangeLabel = $s.ToString("MMM d") + " - " + $e.ToString("MMM d, yyyy")
        }

        Write-JsonResponse $context @{
            season        = $season
            week          = $week
            pollDate      = $scraped.pollTitle
            weekStartDate = $scraped.weekStartDate
            weekEndDate   = $scraped.weekEndDate
            weekDateRange = $dateRangeLabel
            rankings      = $scraped.rankings
        }
    } catch {
        Write-Host "  [ERROR] Poll scraping: $_" -ForegroundColor Red
        Write-ErrorResponse $context ("Poll scraping failed: " + $_)
    }
}

function Handle-ScoresApi($context) {
    $qs        = $context.Request.QueryString
    $team      = if ($qs["team"])      { $qs["team"]      } else { "" }
    $season    = if ($qs["season"])    { $qs["season"]    } else { "2025" }
    $startDate = if ($qs["startDate"]) { $qs["startDate"] } else { "" }
    $endDate   = if ($qs["endDate"])   { $qs["endDate"]   } else { "" }

    if (-not $team) {
        Write-ErrorResponse $context "Missing required parameter: team" 400
        return
    }

    $db          = Get-SchoolsDb
    $schoolEntry = $db.schools.$team

    if (-not $schoolEntry) {
        Write-JsonResponse $context @{
            team        = $team
            knownSchool = $false
            scheduleUrl = $null
            games       = @()
        }
        return
    }

    $scheduleUrl = $schoolEntry.scheduleUrl.TrimEnd('/') + "/$season"

    try {
        $games = Invoke-ScrapeSchedule $scheduleUrl $season $startDate $endDate
        Write-Host "  [SCORES] $team - $($games.Count) games in range." -ForegroundColor DarkGray

        Write-JsonResponse $context @{
            team        = $team
            season      = $season
            scheduleUrl = $scheduleUrl
            knownSchool = $true
            games       = $games
        }
    } catch {
        Write-Host "  [ERROR] Scores for $team : $_" -ForegroundColor Red
        Write-JsonResponse $context @{
            team        = $team
            season      = $season
            scheduleUrl = $scheduleUrl
            knownSchool = $true
            error       = ("Schedule scraping failed: " + $_)
            games       = @()
        }
    }
}

function Handle-SeasonsApi($context) {
    Write-JsonResponse $context @{
        seasons = @(
            @{ value="2025"; label="2025 Season" }
            @{ value="2024"; label="2024 Season" }
            @{ value="2023"; label="2023 Season" }
            @{ value="2022"; label="2022 Season" }
        )
    }
}

function Handle-WeeksApi($context) {
    Write-JsonResponse $context @{
        weeks = @(
            @{ value="preseason"; label="Preseason" }
            @{ value="week-1";    label="Week 1"    }
            @{ value="week-2";    label="Week 2"    }
            @{ value="week-3";    label="Week 3"    }
            @{ value="week-4";    label="Week 4"    }
            @{ value="week-5";    label="Week 5"    }
            @{ value="week-6";    label="Week 6"    }
            @{ value="week-7";    label="Week 7"    }
            @{ value="week-8";    label="Week 8"    }
            @{ value="week-9";    label="Week 9"    }
            @{ value="week-10";   label="Week 10"   }
            @{ value="week-11";   label="Week 11"   }
            @{ value="week-12";   label="Week 12"   }
            @{ value="week-13";   label="Week 13"   }
            @{ value="week-14";   label="Week 14"   }
            @{ value="week-15";   label="Week 15"   }
            @{ value="final";     label="Final"     }
        )
    }
}

function Handle-AddSchoolApi($context) {
    try {
        $reader = New-Object System.IO.StreamReader($context.Request.InputStream)
        $body   = $reader.ReadToEnd()
        $data   = ConvertFrom-Json $body

        if (-not $data.name -or -not $data.scheduleUrl) {
            Write-ErrorResponse $context "Missing name or scheduleUrl" 400
            return
        }

        $db     = Get-SchoolsDb
        $uri    = [System.Uri]$data.scheduleUrl
        $domain = $uri.Host -replace '^www\.', ''
        $entry  = [PSCustomObject]@{ domain = $domain; scheduleUrl = $data.scheduleUrl }
        $db.schools | Add-Member -NotePropertyName $data.name -NotePropertyValue $entry -Force
        $db | ConvertTo-Json -Depth 10 | Set-Content $schoolsFile -Encoding UTF8

        Write-Host "  [DB] Saved: $($data.name) -> $($data.scheduleUrl)" -ForegroundColor Green
        Write-JsonResponse $context @{ success = $true; name = $data.name; scheduleUrl = $data.scheduleUrl }
    } catch {
        Write-ErrorResponse $context ("Failed to save school: " + $_)
    }
}

# ==============================================================
# Static File Handler
# ==============================================================

function Serve-StaticFile($context, [string]$filePath) {
    if (-not (Test-Path $filePath)) {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes("404 Not Found")
        $context.Response.StatusCode      = 404
        $context.Response.ContentType     = "text/plain"
        $context.Response.ContentLength64 = $bytes.Length
        $context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
        $context.Response.OutputStream.Close()
        return
    }
    $ext   = [System.IO.Path]::GetExtension($filePath).ToLower()
    $mime  = if ($mimeTypes.ContainsKey($ext)) { $mimeTypes[$ext] } else { "application/octet-stream" }
    $bytes = [System.IO.File]::ReadAllBytes($filePath)
    $context.Response.StatusCode      = 200
    $context.Response.ContentType     = $mime
    $context.Response.ContentLength64 = $bytes.Length
    $context.Response.Headers.Add("Cache-Control", "no-cache")
    $context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
    $context.Response.OutputStream.Close()
}

# ==============================================================
# Main Request Dispatcher
# ==============================================================

$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://localhost:$Port/")
$listener.Start()

Write-Host ""
Write-Host "  Server running at: http://localhost:$Port" -ForegroundColor Green
Write-Host "  Press Ctrl+C to stop."                    -ForegroundColor Yellow
Write-Host ""

try {
    while ($listener.IsListening) {
        $context = $listener.GetContext()
        $method  = $context.Request.HttpMethod
        $rawUrl  = $context.Request.Url.AbsolutePath.TrimEnd('/')

        Write-Host "[$method] $rawUrl" -ForegroundColor DarkGray

        try {
            if ($method -eq "OPTIONS") {
                $context.Response.Headers.Add("Access-Control-Allow-Origin",  "*")
                $context.Response.Headers.Add("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                $context.Response.Headers.Add("Access-Control-Allow-Headers", "Content-Type")
                $context.Response.StatusCode = 204
                $context.Response.OutputStream.Close()
                continue
            }

            switch ($rawUrl) {
                "/api/poll"    { Handle-PollApi    $context }
                "/api/scores"  { Handle-ScoresApi  $context }
                "/api/seasons" { Handle-SeasonsApi $context }
                "/api/weeks"   { Handle-WeeksApi   $context }
                default {
                    if ($rawUrl -eq "/api/add-school" -and $method -eq "POST") {
                        Handle-AddSchoolApi $context
                    } else {
                        $localPath = ($rawUrl -replace '/', '\').TrimStart('\')
                        $filePath  = if (-not $localPath) {
                            Join-Path $publicDir "index.html"
                        } else {
                            Join-Path $publicDir $localPath
                        }
                        Serve-StaticFile $context $filePath
                    }
                }
            }
        } catch {
            Write-Host "  [ERROR] $_" -ForegroundColor Red
            try { Write-ErrorResponse $context ("Internal server error: " + $_) } catch {}
        }
    }
} finally {
    $listener.Stop()
    Write-Host "Server stopped." -ForegroundColor Yellow
}
