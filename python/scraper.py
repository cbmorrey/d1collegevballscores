import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse
import cache

# Global cache: { url: { 'content': html, 'timestamp': datetime } }
scrape_cache = {}
CACHE_TTL_MINUTES = 5

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"

# Persistent Playwright browser instance (lazy-init)
_playwright_instance = None
_browser_instance = None
_browser_context = None

month_map = {
    'Jan': 1, 'Jan.': 1, 'January': 1,
    'Feb': 2, 'Feb.': 2, 'February': 2,
    'Mar': 3, 'Mar.': 3, 'March': 3,
    'Apr': 4, 'Apr.': 4, 'April': 4,
    'May': 5,
    'Jun': 6, 'Jun.': 6, 'June': 6,
    'Jul': 7, 'Jul.': 7, 'July': 7,
    'Aug': 8, 'Aug.': 8, 'August': 8,
    'Sep': 9, 'Sep.': 9, 'Sept': 9, 'Sept.': 9, 'September': 9,
    'Oct': 10, 'Oct.': 10, 'October': 10,
    'Nov': 11, 'Nov.': 11, 'November': 11,
    'Dec': 12, 'Dec.': 12, 'December': 12
}

def safe_print(msg):
    try:
        print(msg)
    except Exception:
        pass

def parse_game_date(date_str, year):
    if not date_str:
        return None
    # 1. Look for Month Name + Day Number (e.g. "Aug 25", "Sept. 1", "Friday, Sep 5")
    match = re.search(r'\b(Jan(?:uary|\.)?|Feb(?:ruary|\.)?|Mar(?:ch|\.)?|Apr(?:il|\.)?|May|Jun(?:e|\.)?|Jul(?:y|\.)?|Aug(?:ust|\.)?|Sep(?:tember|t\.?|\.|\b)|Oct(?:ober|\.)?|Nov(?:ember|\.)?|Dec(?:ember|\.)?)\s*(\d{1,2})\b', date_str, re.IGNORECASE)
    if match:
        raw_m = match.group(1).strip('.').lower()
        day = int(match.group(2))
        month = None
        for k, v in month_map.items():
            if k.lower().startswith(raw_m[:3]):
                month = v
                break
        if month and 1 <= day <= 31:
            try:
                return datetime(int(year), month, day)
            except ValueError:
                pass
                
    # 2. Look for numeric format e.g. "8/25" or "08/25/2025" or "8-25"
    m_num = re.search(r'\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b', date_str)
    if m_num:
        m_val = int(m_num.group(1))
        d_val = int(m_num.group(2))
        y_val = int(m_num.group(3)) if m_num.group(3) else int(year)
        if y_val < 100:
            y_val += 2000
        if 1 <= m_val <= 12 and 1 <= d_val <= 31:
            try:
                return datetime(y_val, m_val, d_val)
            except ValueError:
                pass
    return None

def fetch_cached(url):
    now = datetime.utcnow()
    if url in scrape_cache:
        entry = scrape_cache[url]
        if (now - entry['timestamp']) < timedelta(minutes=CACHE_TTL_MINUTES):
            safe_print(f"  [CACHE] {url}")
            return entry['content']
            
    safe_print(f"  [FETCH] {url}")
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, headers=headers, timeout=20)
        # Detect Cloudflare challenge pages (403 with "Just a moment" or "Checking your browser")
        if resp.status_code == 403:
            body_preview = resp.text[:500].lower()
            if 'just a moment' in body_preview or 'checking your browser' in body_preview or 'cloudflare' in body_preview:
                safe_print(f"  [CLOUDFLARE] Detected challenge, using browser for {url}")
                content = fetch_with_browser(url)
                if content:
                    scrape_cache[url] = {'content': content, 'timestamp': now}
                    return content
                return ""
        resp.raise_for_status()
        content = resp.text
        scrape_cache[url] = {'content': content, 'timestamp': now}
        return content
    except requests.RequestException as e:
        safe_print(f"  [FETCH ERROR] {e}")
        return ""

def fetch_with_browser(url):
    """Fetch a URL using a headless browser to bypass Cloudflare challenges."""
    global _playwright_instance, _browser_instance, _browser_context
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        safe_print("  [BROWSER ERROR] playwright not installed. Run: pip install playwright && python -m playwright install chromium")
        return ""
    
    try:
        # Lazy-init persistent browser
        if _browser_instance is None:
            safe_print("  [BROWSER] Launching headless browser...")
            _playwright_instance = sync_playwright().start()
            _browser_instance = _playwright_instance.chromium.launch(headless=True)
            _browser_context = _browser_instance.new_context(
                user_agent=USER_AGENT
            )
        
        page = _browser_context.new_page()
        try:
            page.goto(url, wait_until="networkidle", timeout=30000)
            # Wait for real content to load (Cloudflare challenge resolves via JS)
            try:
                page.wait_for_selector("div.dynamic-poll, table, div.content, main, article", timeout=15000)
            except Exception:
                # Even if selector not found, the challenge may have resolved
                pass
            content = page.content()
            safe_print(f"  [BROWSER] Got {len(content)} bytes from {url}")
            return content
        finally:
            page.close()
    except Exception as e:
        safe_print(f"  [BROWSER ERROR] {e}")
        # Reset browser on error so next call retries
        try:
            if _browser_instance:
                _browser_instance.close()
            if _playwright_instance:
                _playwright_instance.stop()
        except Exception:
            pass
        _browser_instance = None
        _browser_context = None
        _playwright_instance = None
        return ""

def scrape_avca(season, week):
    # Check durable disk / memory cache first
    cached = cache.get_cached_poll(season, week)
    if cached:
        return cached

    url = f"https://www.avca.org/polls-awards/polls/?_divisions=division-i-women&_season={season}&_weeks={week}"
    html = fetch_cached(url)
    
    poll_title = ""
    week_start_date = None
    week_end_date = None
    rankings = []
    
    if not html:
        return {"pollTitle": poll_title, "weekStartDate": None, "weekEndDate": None, "rankings": rankings}
        
    soup = BeautifulSoup(html, 'html.parser')
    
    # Find poll title
    h2 = soup.find('h2', class_=re.compile(r'dynamic-title'))
    if h2:
        poll_title = h2.get_text(strip=True)
        
    if week != 'preseason' and poll_title:
        match = re.search(r'([A-Za-z]+\.?)\s+(\d{1,2})', poll_title)
        if match:
            abbr = match.group(1)
            day = match.group(2)
            poll_date = parse_game_date(f"{abbr} {day}", season)
            if poll_date:
                week_start_date = poll_date - timedelta(days=7)
                week_end_date = poll_date - timedelta(days=1)
                
    poll_div = soup.find('div', class_='dynamic-poll')
    if not poll_div:
        return {"pollTitle": poll_title, "weekStartDate": None, "weekEndDate": None, "rankings": rankings}
        
    table = poll_div.find('table')
    if not table:
        return {"pollTitle": poll_title, "weekStartDate": None, "weekEndDate": None, "rankings": rankings}
        
    rows = table.find_all('tr')
    for row in rows:
        if row.find('th'):
            continue
            
        cells = row.find_all('td')
        if len(cells) < 4:
            continue
            
        rank_str = cells[0].get_text(strip=True)
        # Handle tied ranks like "T-21" or "t-21"
        rank_str = re.sub(r'^[Tt]-', '', rank_str)
        if not rank_str.isdigit():
            continue
        rank_int = int(rank_str)
        
        team_raw = cells[1].get_text(strip=True)
        # Remove [first place votes] and (conference)
        team = re.sub(r'\s*\[\d+\]\s*', '', team_raw)
        team = re.sub(r'\s*\([^)]+\)\s*', '', team).strip()
        
        c2 = cells[2].get_text(strip=True)
        c3 = cells[3].get_text(strip=True)
        
        record = ""
        points = 0
        
        if re.match(r'^\d+-\d+$', c2):
            record = c2
            try:
                points = int(c3.replace(',', ''))
            except ValueError:
                points = 0
        else:
            try:
                points = int(c2.replace(',', ''))
            except ValueError:
                points = 0
            record = c3
            
        prev_val = None
        if len(cells) >= 5:
            prev_str = re.sub(r'^[Tt]-', '', cells[4].get_text(strip=True))
            if prev_str.isdigit():
                prev_val = int(prev_str)
                
        rankings.append({
            "rank": rank_int,
            "team": team,
            "record": record,
            "points": points,
            "prev": prev_val
        })
        
    result = {
        "pollTitle": poll_title,
        "weekStartDate": week_start_date.strftime("%Y-%m-%d") if week_start_date else None,
        "weekEndDate": week_end_date.strftime("%Y-%m-%d") if week_end_date else None,
        "rankings": rankings
    }
    if rankings and len(rankings) > 0:
        cache.save_cached_poll(season, week, result)
    return result

def _scrape_schedule_internal(schedule_url, season, start_date_str, end_date_str):
    html = fetch_cached(schedule_url)
    if not html:
        return None
        
    parsed_uri = urlparse(schedule_url)
    origin = f"{parsed_uri.scheme}://{parsed_uri.netloc}"
    season_year = str(season).split('-')[0] if season else "2025"
    
    dt_start = None
    dt_end = None
    if start_date_str:
        try:
            dt_start = datetime.strptime(start_date_str, "%Y-%m-%d")
        except ValueError:
            pass
    if end_date_str:
        try:
            dt_end = datetime.strptime(end_date_str, "%Y-%m-%d")
        except ValueError:
            pass
            
    soup = BeautifulSoup(html, 'html.parser')
    games = []
    
    # 1. Try standard new sidearm cards
    cards = soup.find_all('div', attrs={'data-test-id': 's-game-card-standard__root'})
    
    for card in cards:
        date_str = ""
        game_date = None
        date_span = card.find(attrs={'data-test-id': 's-game-card-standard__header-game-date-details'})
        if date_span:
            span = date_span.find('span')
            if span:
                date_str = span.get_text(strip=True)
                game_date = parse_game_date(date_str, season_year)
                
        if dt_start and dt_end:
            if not game_date or game_date < dt_start or game_date > dt_end:
                continue
                
        opponent = ""
        opp_elem = card.find(attrs={'data-test-id': 's-game-card-standard__header-team-opponent-link'})
        if opp_elem:
            opponent = opp_elem.get_text(strip=True)
        if not opponent:
            continue
            
        location = "Home"
        stamp = card.find('span', class_=re.compile(r's-stamp__text'))
        if stamp:
            txt = stamp.get_text(strip=True).lower()
            if txt == 'at':
                location = "Away"
            elif txt.startswith('vs'):
                location = "Neutral"
                
        result = ""
        score = ""
        score_elem = card.find(attrs={'data-test-id': 's-game-card-standard__header-game-team-score'})
        if score_elem:
            raw = score_elem.get_text(strip=True)
            match = re.match(r'^([WLwl]),?\s*(.+)$', raw)
            if match:
                result = match.group(1).upper()
                score = match.group(2).strip()
                
        box_score_url = ""
        recap_url = ""
        
        box_link = card.find('a', class_=re.compile(r's-game-card__content__button-icon-boxscore'))
        if box_link and box_link.has_attr('href'):
            href = box_link['href']
            box_score_url = href if href.startswith('http') else origin + href
            
        recap_link = card.find('a', class_=re.compile(r's-game-card__content__button-icon-recap'))
        if recap_link and recap_link.has_attr('href'):
            href = recap_link['href']
            recap_url = href if href.startswith('http') else origin + href

        time_str = ""
        time_el = card.find(attrs={'aria-label': 'Event Time'})
        if time_el:
            time_str = time_el.get_text(strip=True)
        if not time_str:
            header_p = card.find(attrs={'data-test-id': 's-game-card-standard__header-game-time'})
            if header_p:
                m = re.search(r'(\d{1,2}:\d{2}\s*(?:[ap]\.?m\.?)(?:\s*[A-Z]{2,4})?)', header_p.get_text(' ', strip=True), re.I)
                if m:
                    time_str = m.group(1)
            
        games.append({
            "date": date_str,
            "dateIso": game_date.strftime("%Y-%m-%d") if game_date else None,
            "time": time_str,
            "opponent": opponent,
            "location": location,
            "result": result,
            "score": score,
            "boxScoreUrl": box_score_url,
            "recapUrl": recap_url
        })
        
    if games:
        return games
        
    # 2. Try old sidearm layout (like Dayton)
    old_cards = soup.find_all('li', class_=re.compile(r'sidearm-schedule-game\b'))
    
    for card in old_cards:
        date_str = ""
        game_date = None
        
        # Dayton format date is inside a div or span
        date_elem = card.find('div', class_=re.compile(r'sidearm-schedule-game-opponent-date'))
        if not date_elem:
            date_elem = card.find('span', class_=re.compile(r'sidearm-schedule-game-opponent-date'))
            
        if date_elem:
            date_str = date_elem.get_text(strip=True)
            date_str = re.sub(r'\(.*?\)', '', date_str).strip()
            game_date = parse_game_date(date_str, season_year)
        else:
            # Try to extract from aria-label
            opp_name_elem = card.find('div', class_='sidearm-schedule-game-opponent-name')
            if opp_name_elem and opp_name_elem.find('a'):
                aria = opp_name_elem.find('a').get('aria-label', '')
                m = re.search(r'on\s+([A-Za-z]+\.?\s+\d{1,2})', aria)
                if m:
                    date_str = m.group(1)
                    game_date = parse_game_date(date_str, season_year)
                    
        opp_name_elem = card.find('div', class_='sidearm-schedule-game-opponent-name')
        if not opp_name_elem:
            continue
            
        if dt_start and dt_end:
            if not game_date or game_date < dt_start or game_date > dt_end:
                continue
                
        opponent = opp_name_elem.get_text(strip=True)
        # Location
        location = "Home"
        loc_indicator = card.find('span', class_=re.compile(r'sidearm-schedule-game-opponent-text'))
        if loc_indicator:
            txt = loc_indicator.get_text(strip=True).lower()
            if 'at ' in txt:
                location = 'Away'
            elif 'vs' in txt:
                location = 'Neutral'
                
        result = ""
        score = ""
        res_elem = card.find('div', class_=re.compile(r'sidearm-schedule-game-result'))
        if res_elem:
            spans = res_elem.find_all('span')
            if len(spans) >= 2:
                result = spans[0].get_text(strip=True).replace(',', '')
                score = spans[1].get_text(strip=True)
            else:
                raw = res_elem.get_text(strip=True)
                match = re.match(r'^([WLwl]),?\s*(.+)$', raw)
                if match:
                    result = match.group(1).upper()
                    score = match.group(2).strip()
                    
        box_score_url = ""
        recap_url = ""
        
        box_link = card.find('li', class_='sidearm-schedule-game-links-boxscore')
        if box_link and box_link.find('a'):
            href = box_link.find('a')['href']
            box_score_url = href if href.startswith('http') else origin + href
            
        recap_link = card.find('li', class_='sidearm-schedule-game-links-recap')
        if recap_link and recap_link.find('a'):
            href = recap_link.find('a')['href']
            recap_url = href if href.startswith('http') else origin + href

        time_str = ""
        date_elem_time = card.find('div', class_=re.compile(r'sidearm-schedule-game-opponent-date'))
        if not date_elem_time:
            date_elem_time = card.find('span', class_=re.compile(r'sidearm-schedule-game-opponent-date'))
        if date_elem_time:
            raw_time_text = date_elem_time.get_text(' ', strip=True)
            m = re.search(r'(\d{1,2}:\d{2}\s*(?:[ap]\.?m\.?)(?:\s*[A-Z]{2,4})?)', raw_time_text, re.I)
            if m:
                time_str = m.group(1)
        if not time_str:
            m = re.search(r'\b(\d{1,2}:\d{2}\s*(?:AM|PM|a\.m\.|p\.m\.)(?:\s*[A-Z]{2,4})?)', card.get_text(' ', strip=True), re.I)
            if m:
                time_str = m.group(1)
            
        games.append({
            "date": date_str,
            "dateIso": game_date.strftime("%Y-%m-%d") if game_date else None,
            "time": time_str,
            "opponent": opponent,
            "location": location,
            "result": result,
            "score": score,
            "boxScoreUrl": box_score_url,
            "recapUrl": recap_url
        })
        
    if games:
        return games
        
    # 3. Try WMT Digital layout (Stanford, Nebraska, Texas A&M, ASU, BYU, Penn State, Purdue, UCLA, etc.)
    wmt_items = soup.find_all('div', class_=lambda c: c and any(k in c.split() for k in ['schedule-event', 'schedule-event-item', 'schedule-item-block']))
    
    for item in wmt_items:
        date_str = ""
        game_date = None
        
        # Check all known WMT date element classes
        date_classes = [
            'event-date-item__box',
            'schedule-event-date',
            'schedule-event-time__box',
            'schedule-event-time__day',
            'schedule-event-date__day',
            'schedule-event-date__month-day',
            'schedule-event-date__time',
            'schedule-event-grid-date-mobile__box',
            'schedule-event-grid-date__box',
            'schedule-event-grid-date'
        ]
        for cls in date_classes:
            date_box = item.find(class_=cls)
            if date_box:
                raw_date = date_box.get_text(' ', strip=True)
                game_date = parse_game_date(raw_date, season_year)
                if game_date:
                    m = re.search(r'([A-Za-z]+\.?\s+\d{1,2})', raw_date)
                    if m:
                        date_str = m.group(1)
                    break
                
        # Strict Date Range Filtering
        if dt_start and dt_end:
            if not game_date or game_date < dt_start or game_date > dt_end:
                continue
                
        # Opponent extraction across all WMT variants
        opponent = ""
        opp_selectors = [
            ('strong', 'schedule-default-event__opponent-name'),
            ('span', 'schedule-default-event__opponent-name'),
            ('div', 'schedule-item-team__opponent'),
            ('strong', 'schedule-default-event__title'),
            ('div', 'schedule-event-default__opponent-box'),
            ('strong', 'schedule-event-item-default__opponent-name'),
            ('strong', 'schedule-event-item__opponent-name'),
            ('div', 'schedule-event-item-team__name'),
            ('div', 'schedule-event-item-team__name-row'),
            ('div', 'schedule-event-item-default__team-content'),
            ('strong', 'schedule-default-event__name')
        ]
        for tag, cls in opp_selectors:
            elem = item.find(tag, class_=lambda c: c and cls in c)
            if elem:
                # If it's an opponent-box container, find the inner name element
                if 'opponent-box' in cls:
                    name_child = elem.find(class_=re.compile(r'name'))
                    if name_child:
                        elem = name_child
                raw_opp = elem.get_text(' ', strip=True)
                raw_opp = re.sub(r'^(at|vs\.?)\s*', '', raw_opp, flags=re.IGNORECASE)
                raw_opp = re.sub(r'^\(#(\d+)\)\s*', r'#\1 ', raw_opp)
                raw_opp = re.sub(r'^\((\d+)\)\s*', r'#\1 ', raw_opp)
                opponent = raw_opp.strip()
                if opponent:
                    break
                
        if not opponent:
            continue
            
        # Location
        location = "Home"
        venue_span = item.find('span', class_='schedule-item-block__venue')
        if venue_span:
            v_txt = venue_span.get_text(strip=True).lower()
            if 'away' in v_txt:
                location = "Away"
            elif 'neutral' in v_txt:
                location = "Neutral"
            elif 'home' in v_txt:
                location = "Home"
        else:
            loc_div = item.find('div', class_=lambda c: c and 'schedule-event-item__top--' in c)
            if not loc_div:
                loc_div = item.find('div', class_=lambda c: c and 'schedule-event-venue__type--' in c)
            
            if loc_div:
                classes = ' '.join(loc_div['class'])
                if 'away' in classes:
                    location = "Away"
                elif 'neutral' in classes:
                    location = "Neutral"
            else:
                # Check divider element (ASU / TAMU style)
                divider = item.find(class_=re.compile(r'divider'))
                if divider:
                    d_text = divider.get_text(strip=True).lower()
                    if 'at' in d_text:
                        location = "Away"
                    elif 'vs' in d_text:
                        location = "Home"
                    
        # Result & Score
        result = ""
        score = ""
        result_div = item.find('div', class_=lambda c: c and any(k in c for k in ['schedule-event-item-result__wrapper', 'schedule-event-grid-result', 'schedule-event-item-result', 'schedule-item-block__result']))
        if result_div:
            raw_result = result_div.get_text(' ', strip=True)
            raw_result = re.sub(r'(?:Win|Loss)', '', raw_result, flags=re.IGNORECASE)
            raw_result = re.sub(r'\(.*?\)', '', raw_result).strip()
            m = re.match(r'^([WL])[,\s]+(.+)$', raw_result)
            if m:
                result = m.group(1).upper()
                score = m.group(2).strip()
            else:
                m = re.match(r'^([WL])(.+)$', raw_result)
                if m:
                    result = m.group(1).upper()
                    score = m.group(2).strip()
                
        # Links
        box_score_url = ""
        recap_url = ""
        
        box_link = item.find('a', class_=lambda c: c and ('schedule-event-links__link--boxscore' in c or 'schedule-event-box-score-link' in c))
        if box_link and box_link.has_attr('href'):
            href = box_link['href']
            box_score_url = href if href.startswith('http') else origin + href
            
        recap_link = item.find('a', class_=lambda c: c and ('schedule-event-links__link--postgame' in c or 'schedule-event-recap-link' in c))
        if recap_link and recap_link.has_attr('href'):
            href = recap_link['href']
            recap_url = href if href.startswith('http') else origin + href
            
        # Fallback text-based links
        if not box_score_url or not recap_url:
            bottom_links = item.find_all('a', class_=lambda c: c and any(k in c for k in ['schedule-event-links__link', 'schedule-event-bottom__link', 'schedule-event-item-links__link', 'schedule-event-mobile-content__link']))
            for a in bottom_links:
                link_text = a.get_text(strip=True).lower()
                href = a.get('href', '')
                if not href:
                    continue
                full_href = href if href.startswith('http') else origin + href
                if 'box score' in link_text and 'pdf' not in link_text and not box_score_url:
                    box_score_url = full_href
                elif ('recap' in link_text or 'news/' in href) and 'cinematic' not in link_text and not recap_url:
                    recap_url = full_href
            
        time_str = ""
        for time_cls in ['schedule-event-time__label', 'schedule-event-date__clock']:
            t_el = item.find(class_=time_cls)
            if t_el:
                time_str = t_el.get_text(strip=True)
                break
        if not time_str:
            for t_tag in item.find_all(['time', 'span']):
                m = re.search(r'\b(\d{1,2}:\d{2}\s*(?:AM|PM|a\.m\.|p\.m\.)(?:\s*[A-Z]{2,4})?)', t_tag.get_text(strip=True), re.I)
                if m:
                    time_str = m.group(1)
                    break

        games.append({
            "date": date_str,
            "dateIso": game_date.strftime("%Y-%m-%d") if game_date else None,
            "time": time_str,
            "opponent": opponent,
            "location": location,
            "result": result,
            "score": score,
            "boxScoreUrl": box_score_url,
            "recapUrl": recap_url
        })
        
    if games:
        # Deduplicate games by (dateIso, opponent)
        deduped = []
        seen = set()
        for g in games:
            key = (g['dateIso'], g['opponent'].lower())
            if key not in seen:
                seen.add(key)
                deduped.append(g)
        return deduped
        
    # 4. Try WordPress/custom theme layout (Kentucky)
    wp_items = soup.find_all('div', class_='schedule-item')
    for item in wp_items:
        date_str = ""
        game_date = None
        
        # Date
        date_div = item.find('div', class_='schedule-item__date')
        if date_div:
            raw_date = date_div.get_text(' ', strip=True)
            game_date = parse_game_date(raw_date, season_year)
            m = re.search(r'([A-Za-z]+\.?\s+\d{1,2})', raw_date)
            if m:
                date_str = m.group(1)
                
        if dt_start and dt_end:
            if not game_date or game_date < dt_start or game_date > dt_end:
                continue
                
        # Opponent
        opponent = ""
        team_div = item.find('div', class_='schedule-item__team')
        if team_div:
            h3 = team_div.find('h3')
            if h3:
                opponent = h3.get_text(strip=True)
            else:
                opponent = team_div.get_text(strip=True).split(' ')[0]
                
        if not opponent:
            continue
            
        # Location
        location = "Home"
        info_div = item.find('div', class_='schedule-item__info')
        if info_div:
            info_text = info_div.get_text(' ', strip=True).lower()
            if ' at ' in info_text:
                location = "Away"
            elif ' vs ' in info_text or ' vs. ' in info_text:
                location = "Neutral"
                
        # Result and Score
        result = ""
        score = ""
        res_span = item.find('span', class_='schedule-item__result')
        if res_span:
            res_text = res_span.get_text(strip=True)
            m = re.match(r'^([WL])\s*(.+)$', res_text)
            if m:
                result = m.group(1).upper()
                score = m.group(2).strip()
                
        # Links
        box_score_url = ""
        recap_url = ""
        links = item.find_all('a', class_='schedule-item__link')
        for a in links:
            link_text = a.get_text(strip=True).lower()
            href = a.get('href', '')
            if not href:
                continue
            full_href = href if href.startswith('http') else origin + href
            
            if 'box score' in link_text and 'pdf' not in link_text and not box_score_url:
                box_score_url = full_href
            elif 'recap' in link_text and not recap_url:
                recap_url = full_href
                
        time_str = ""
        res_span_check = item.find('span', class_='schedule-item__result')
        if res_span_check:
            txt = res_span_check.get_text(strip=True)
            m_time = re.search(r'(\d{1,2}:\d{2}\s*(?:[ap]\.?m\.?)(?:\s*[A-Z]{2,4})?)', txt, re.I)
            if m_time and not re.match(r'^[WL]', txt):
                time_str = m_time.group(1)
        if not time_str:
            m_time = re.search(r'\b(\d{1,2}:\d{2}\s*(?:AM|PM|a\.m\.|p\.m\.)(?:\s*[A-Z]{2,4})?)', item.get_text(' ', strip=True), re.I)
            if m_time:
                time_str = m_time.group(1)

        games.append({
            "date": date_str,
            "dateIso": game_date.strftime("%Y-%m-%d") if game_date else None,
            "time": time_str,
            "opponent": opponent,
            "location": location,
            "result": result,
            "score": score,
            "boxScoreUrl": box_score_url,
            "recapUrl": recap_url
        })
        
    if games:
        # Deduplicate games by (dateIso, opponent)
        deduped = []
        seen = set()
        for g in games:
            key = (g['dateIso'], g['opponent'].lower())
            if key not in seen:
                seen.add(key)
                deduped.append(g)
        return deduped

    # 5. Try Miami / Hurricanes custom layout (div.item with div.date and div.name)
    miami_items = soup.find_all('div', class_=lambda c: c and 'item' in c.split())
    for item in miami_items:
        date_div = item.find('div', class_='date')
        name_div = item.find('div', class_='name')
        if not date_div or not name_div:
            continue
            
        # Date
        date_str = ""
        game_date = None
        span_date = date_div.find('span')
        if span_date:
            raw_date = span_date.get_text(strip=True)
        else:
            raw_date = date_div.get_text(' ', strip=True)
            
        game_date = parse_game_date(raw_date, season_year)
        if game_date:
            m = re.search(r'([A-Za-z]+\.?\s+\d{1,2})', raw_date)
            if m:
                date_str = m.group(1)
                
        if dt_start and dt_end:
            if not game_date or game_date < dt_start or game_date > dt_end:
                continue
                
        # Opponent
        h3 = name_div.find('h3')
        if not h3:
            continue
        # Remove small tags (like (EXH))
        for sm in h3.find_all('small'):
            sm.decompose()
        raw_opp = h3.get_text(' ', strip=True)
        raw_opp = re.sub(r'^(at|vs\.?)\s*', '', raw_opp, flags=re.IGNORECASE)
        raw_opp = re.sub(r'^\(#(\d+)\)\s*', r'#\1 ', raw_opp)
        raw_opp = re.sub(r'^\((\d+)\)\s*', r'#\1 ', raw_opp)
        opponent = raw_opp.strip()
        if not opponent:
            continue
            
        # Location
        location = "Home"
        status_div = item.find('div', class_='status')
        if status_div:
            st = status_div.get_text(strip=True).lower()
            if 'away' in st:
                location = "Away"
            elif 'neutral' in st:
                location = "Neutral"
            elif 'home' in st:
                location = "Home"
        else:
            classes = item.get('class', [])
            if 'away' in classes:
                location = "Away"
            elif 'neutral' in classes:
                location = "Neutral"
                
        # Result and Score
        result = ""
        score = ""
        res_div = item.find('div', class_=lambda c: c and 'result' in c)
        if res_div:
            strong_tag = res_div.find('strong')
            if strong_tag:
                res_char = strong_tag.get_text(strip=True).upper()
                if res_char in ['W', 'L']:
                    result = res_char
            raw_res = res_div.get_text(' ', strip=True)
            raw_res = re.sub(r'COMPLETED,?', '', raw_res, flags=re.IGNORECASE).strip()
            m = re.search(r'(\d+-\d+)', raw_res)
            if m:
                score = m.group(1)
                
        # Links
        box_score_url = ""
        recap_url = ""
        box_link = item.find('a', class_=lambda c: c and 'schedule-event-link--boxscore' in c)
        if box_link and box_link.has_attr('href'):
            href = box_link['href']
            box_score_url = href if href.startswith('http') else origin + href
            
        recap_link = item.find('a', class_=lambda c: c and 'schedule-event-link--postgame' in c)
        if recap_link and recap_link.has_attr('href'):
            href = recap_link['href']
            recap_url = href if href.startswith('http') else origin + href
            
        if not box_score_url or not recap_url:
            for a in item.find_all('a'):
                txt = a.get_text(strip=True).lower()
                href = a.get('href', '')
                if not href:
                    continue
                full_href = href if href.startswith('http') else origin + href
                if 'boxscore' in txt and 'pdf' not in txt and not box_score_url:
                    box_score_url = full_href
                elif 'recap' in txt and not recap_url:
                    recap_url = full_href
                    
        time_str = ""
        if date_div:
            for t_tag in date_div.find_all('time'):
                txt = t_tag.get_text(strip=True)
                if re.search(r'\d{1,2}:\d{2}', txt):
                    time_str = txt
                    break
        if not time_str:
            m_time = re.search(r'\b(\d{1,2}:\d{2}\s*(?:AM|PM|a\.m\.|p\.m\.)(?:\s*[A-Z]{2,4})?)', item.get_text(' ', strip=True), re.I)
            if m_time:
                time_str = m_time.group(1)

        games.append({
            "date": date_str,
            "dateIso": game_date.strftime("%Y-%m-%d") if game_date else None,
            "time": time_str,
            "opponent": opponent,
            "location": location,
            "result": result,
            "score": score,
            "boxScoreUrl": box_score_url,
            "recapUrl": recap_url
        })
        
    # Deduplicate games by (dateIso, opponent)
    deduped = []
    seen = set()
    for g in games:
        key = (g['dateIso'], g['opponent'].lower())
        if key not in seen:
            seen.add(key)
            deduped.append(g)

    return deduped

def scrape_schedule(schedule_url, season, start_date_str, end_date_str, team_name=None, allow_stale=False, offline_only=False):
    """
    Public entry point for scraping a team's schedule.
    Checks and populates durable disk cache when team_name is provided.
    """
    if team_name:
        cached = cache.get_cached_schedule(team_name, season, start_date_str, end_date_str, allow_stale=allow_stale)
        if cached is not None:
            return cached

    if offline_only:
        return []

    games = _scrape_schedule_internal(schedule_url, season, start_date_str, end_date_str)
    if games is None:
        return []

    if team_name:
        cache.save_cached_schedule(team_name, season, start_date_str, end_date_str, games)

    return games

def close_browser():
    """Cleanly close the shared Playwright browser instance if started."""
    global _playwright_instance, _browser_instance, _browser_context
    try:
        if _browser_instance:
            _browser_instance.close()
        if _playwright_instance:
            _playwright_instance.stop()
    except Exception:
        pass
    _browser_instance = None
    _browser_context = None
    _playwright_instance = None

def build_upcoming_slate(rankings, season, start_date_str, end_date_str, db_schools, allow_stale=False, offline_only=False):
    """
    Constructs a deduplicated list of upcoming matches for the Top 25 teams
    within [start_date_str, end_date_str], ordered by Top 25 team rank.
    """
    if not rankings or not start_date_str or not end_date_str:
        return []
        
    # Build lookup map of lowercase team names to their ranking
    rank_map = {}
    for r in rankings:
        t = r.get('team', '').strip()
        rk = r.get('rank')
        if t and rk is not None:
            rank_map[t.lower()] = rk
            # Common abbreviations and alternate forms
            if t.lower() == 'pittsburgh':
                rank_map['pitt'] = rk
            elif t.lower() == 'arizona state':
                rank_map['asu'] = rk
            elif t.lower() == 'florida state':
                rank_map['fsu'] = rk
            elif t.lower() == 'texas a&m':
                rank_map['tamu'] = rk
                rank_map['texas am'] = rk
            elif t.lower() == 'mississippi':
                rank_map['ole miss'] = rk

    # Sort rankings by rank 1..25
    sorted_rankings = sorted(rankings, key=lambda x: x.get('rank', 999))
    
    seen_matches = set()
    slate = []
    
    for r in sorted_rankings:
        team_name = r.get('team')
        team_rank = r.get('rank')
        if not team_name:
            continue
            
        school_entry = db_schools.get(team_name)
        if not school_entry:
            continue
            
        base_url = school_entry.get("scheduleUrl", "").rstrip('/')
        season_slug = season
        if school_entry.get("seasonFormat") == "YYYY-YY" or team_name == "Georgia Tech" or "ramblinwreck.com" in base_url or "miamihurricanes.com" in base_url:
            if '-' not in season and len(season) == 4 and season.isdigit():
                next_yy = str((int(season) + 1) % 100).zfill(2)
                season_slug = f"{season}-{next_yy}"
        schedule_url = f"{base_url}/{season_slug}"
        
        try:
            games = scrape_schedule(
                schedule_url, season, start_date_str, end_date_str,
                team_name=team_name, allow_stale=allow_stale, offline_only=offline_only
            )
        except Exception as e:
            safe_print(f"  [SLATE ERROR] {team_name}: {e}")
            games = []
            
        for g in games:
            opp_raw = g.get('opponent', '').strip()
            if not opp_raw:
                continue
                
            # Check for rank embedded in opponent string (e.g. "#4 Pitt", "(#21) Utah")
            embedded_rank = None
            m_rank = re.match(r'^(?:#|No\.\s*|\()(\d+)\)?\s*', opp_raw, re.I)
            if m_rank:
                try:
                    embedded_rank = int(m_rank.group(1))
                except ValueError:
                    pass
                    
            opp_base = re.sub(r'^(?:#\d+|No\.\s*\d+|\(\s*#?\d+\s*\))\s*', '', opp_raw, flags=re.I).strip()
            
            # Resolve rank from poll map first, then embedded rank
            opp_rank = rank_map.get(opp_base.lower(), embedded_rank)
            
            # Key for deduplication across the two participating schools
            # Normalize names to lowercase and sort the pair
            t1_norm = team_name.lower()
            t2_norm = opp_base.lower()
            match_key = (g.get('dateIso'), tuple(sorted([t1_norm, t2_norm])))
            
            if match_key in seen_matches:
                continue
            seen_matches.add(match_key)
            
            loc = g.get('location', 'Home')
            if loc == 'Home':
                home_team = team_name
                home_rank = team_rank
                away_team = opp_base
                away_rank = opp_rank
                is_neutral = False
            elif loc == 'Away':
                home_team = opp_base
                home_rank = opp_rank
                away_team = team_name
                away_rank = team_rank
                is_neutral = False
            else:
                # Neutral site
                home_team = team_name
                home_rank = team_rank
                away_team = opp_base
                away_rank = opp_rank
                is_neutral = True

            # Determine score breakdown if match has completed
            res = g.get('result', '').strip().upper()
            sc = g.get('score', '').strip()
            is_completed = bool(res or sc)
            home_score = None
            away_score = None
            winner = None
            
            if sc:
                m_sc = re.search(r'(\d+)\s*[-–]\s*(\d+)', sc)
                if m_sc:
                    s1, s2 = int(m_sc.group(1)), int(m_sc.group(2))
                    hi, lo = max(s1, s2), min(s1, s2)
                    if res == 'W':
                        prim_sets, opp_sets = hi, lo
                    elif res == 'L':
                        prim_sets, opp_sets = lo, hi
                    else:
                        prim_sets, opp_sets = s1, s2
                        
                    if team_name.lower() == home_team.lower():
                        home_score, away_score = prim_sets, opp_sets
                    else:
                        away_score, home_score = prim_sets, opp_sets
                        
                    if home_score is not None and away_score is not None:
                        if home_score > away_score:
                            winner = 'home'
                        elif away_score > home_score:
                            winner = 'away'
            elif res:
                winner = 'home' if (res == 'W' and team_name.lower() == home_team.lower()) or (res == 'L' and team_name.lower() != home_team.lower()) else 'away'
                
            slate.append({
                "primaryTeam": team_name,
                "primaryRank": team_rank,
                "homeTeam": home_team,
                "homeRank": home_rank,
                "awayTeam": away_team,
                "awayRank": away_rank,
                "isNeutral": is_neutral,
                "location": loc,
                "date": g.get('date', ''),
                "dateIso": g.get('dateIso', ''),
                "time": g.get('time', ''),
                "result": res,
                "score": sc,
                "isCompleted": is_completed,
                "homeScore": home_score,
                "awayScore": away_score,
                "winner": winner,
                "boxScoreUrl": g.get('boxScoreUrl', ''),
                "recapUrl": g.get('recapUrl', '')
            })
            
    return slate
