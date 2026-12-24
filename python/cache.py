import os
import json
import re
from datetime import datetime, timedelta

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CACHE_DIR = os.path.join(ROOT_DIR, 'cache')
POLLS_DIR = os.path.join(CACHE_DIR, 'polls')
SCHEDULES_DIR = os.path.join(CACHE_DIR, 'schedules')
TOURNAMENTS_DIR = os.path.join(CACHE_DIR, 'tournaments')

# Ensure cache directories exist
os.makedirs(POLLS_DIR, exist_ok=True)
os.makedirs(SCHEDULES_DIR, exist_ok=True)
os.makedirs(TOURNAMENTS_DIR, exist_ok=True)

# In-memory tier: { key: { 'cachedAt': dt, 'isFinal': bool, 'data': ... } }
_memory_cache = {}

# Current week non-final cache TTL
CURRENT_WEEK_TTL_HOURS = 1

def safe_print(msg):
    try:
        print(msg)
    except Exception:
        pass

def clean_team_slug(team_name):
    if not team_name:
        return 'unknown'
    slug = re.sub(r'[^a-zA-Z0-9_-]', '_', team_name.strip().lower())
    slug = re.sub(r'_+', '_', slug).strip('_')
    return slug or 'unknown'

def _atomic_write_json(file_path, data_obj):
    dir_name = os.path.dirname(file_path)
    os.makedirs(dir_name, exist_ok=True)
    temp_path = f"{file_path}.tmp.{os.getpid()}"
    try:
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(data_obj, f, indent=2, ensure_ascii=False)
        if os.path.exists(file_path):
            os.replace(temp_path, file_path)
        else:
            os.rename(temp_path, file_path)
    except Exception as e:
        safe_print(f"  [CACHE WRITE ERROR] {file_path}: {e}")
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

# ── Poll Caching ──────────────────────────────────────────────

def get_cached_poll(season, week):
    mem_key = f"poll:{season}:{week}"
    if mem_key in _memory_cache:
        safe_print(f"  [CACHE MEM HIT] Poll {season} {week}")
        return _memory_cache[mem_key]

    file_path = os.path.join(POLLS_DIR, f"{season}_{week}.json")
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                entry = json.load(f)
            data = entry.get('data')
            if data and data.get('rankings') and len(data['rankings']) > 0:
                _memory_cache[mem_key] = data
                safe_print(f"  [CACHE DISK HIT] Poll {season} {week}")
                return data
        except Exception as e:
            safe_print(f"  [CACHE READ ERROR] {file_path}: {e}")

    return None

def save_cached_poll(season, week, poll_data):
    if not poll_data or not poll_data.get('rankings') or len(poll_data['rankings']) == 0:
        return

    mem_key = f"poll:{season}:{week}"
    _memory_cache[mem_key] = poll_data

    entry = {
        "cachedAt": datetime.utcnow().isoformat() + "Z",
        "season": str(season),
        "week": str(week),
        "isFinal": True,
        "data": poll_data
    }
    file_path = os.path.join(POLLS_DIR, f"{season}_{week}.json")
    _atomic_write_json(file_path, entry)
    safe_print(f"  [CACHE SAVED] Poll {season} {week} -> {file_path}")

_POLL_DATE_RE = re.compile(
    r'\b(Jan(?:uary|\.)?|Feb(?:ruary|\.)?|Mar(?:ch|\.)?|Apr(?:il|\.)?|May|Jun(?:e|\.)?|Jul(?:y|\.)?|Aug(?:ust|\.)?|Sep(?:tember|t\.?|\.|\b)|Oct(?:ober|\.)?|Nov(?:ember|\.)?|Dec(?:ember|\.)?)\s+(\d{1,2})\b',
    re.IGNORECASE
)

def extract_poll_date(poll_title):
    """Extract short month/day string (e.g. 'Nov. 16', 'Aug. 10') from AVCA poll title."""
    if not poll_title:
        return None
    m = _POLL_DATE_RE.search(poll_title)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return None

def get_cached_poll_dates(season):
    """
    Return a dict mapping week -> short poll date string (or None if cached without a parseable date)
    for all cached polls in the given season.
    """
    result = {}
    prefix = f"{season}_"
    if not os.path.exists(POLLS_DIR):
        return result

    for fname in os.listdir(POLLS_DIR):
        if not (fname.startswith(prefix) and fname.endswith('.json')):
            continue
        week_key = fname[len(prefix):-5]
        mem_key = f"poll:{season}:{week_key}"
        data = _memory_cache.get(mem_key)
        if data is None:
            file_path = os.path.join(POLLS_DIR, fname)
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    entry = json.load(f)
                data = entry.get('data')
                if data and data.get('rankings'):
                    _memory_cache[mem_key] = data
            except Exception as e:
                safe_print(f"  [CACHE READ ERROR] {file_path}: {e}")
                continue

        if data and data.get('rankings'):
            result[week_key] = extract_poll_date(data.get('pollTitle', ''))

    return result

# ── Schedule Caching ──────────────────────────────────────────

def is_schedule_final(season, start_date, end_date, games):
    now = datetime.now()
    
    # Historical season
    try:
        s_year = int(str(season).split('-')[0])
        if s_year < now.year:
            return True
    except (ValueError, TypeError):
        pass

    if end_date:
        try:
            dt_end = datetime.strptime(end_date, "%Y-%m-%d")
            # If week ended more than 1 day ago, it is final
            if now.date() > (dt_end.date() + timedelta(days=1)):
                return True
            # If week ended today or yesterday and all games have results
            if now.date() >= dt_end.date() and games and len(games) > 0:
                all_completed = all(bool(g.get('result') or g.get('score')) for g in games)
                if all_completed:
                    return True
        except ValueError:
            pass

    return False

def _schedule_folder_and_file(team, season, start_date, end_date):
    if start_date and end_date:
        folder_name = f"{season}_{start_date}_{end_date}"
    else:
        folder_name = f"{season}_all"
    
    team_slug = clean_team_slug(team)
    folder_path = os.path.join(SCHEDULES_DIR, folder_name)
    file_path = os.path.join(folder_path, f"{team_slug}.json")
    return folder_path, file_path

def get_cached_schedule(team, season, start_date, end_date, allow_stale=False):
    if not team:
        return None

    mem_key = f"sched:{season}:{start_date}:{end_date}:{clean_team_slug(team)}"
    if mem_key in _memory_cache:
        mem_entry = _memory_cache[mem_key]
        if mem_entry.get('isFinal') or allow_stale:
            safe_print(f"  [CACHE MEM HIT] Schedule {team} ({season} {start_date} to {end_date})")
            return mem_entry.get('data')
        # Check TTL for in-progress week
        cached_at = mem_entry.get('cachedAt')
        if cached_at:
            try:
                dt_cached = datetime.fromisoformat(cached_at.replace("Z", "+00:00")).replace(tzinfo=None)
                if (datetime.utcnow() - dt_cached) < timedelta(hours=CURRENT_WEEK_TTL_HOURS):
                    safe_print(f"  [CACHE MEM FRESH] Schedule {team} ({season} {start_date} to {end_date})")
                    return mem_entry.get('data')
            except Exception:
                pass

    _, file_path = _schedule_folder_and_file(team, season, start_date, end_date)
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                entry = json.load(f)
            
            data = entry.get('data', [])
            is_final = entry.get('isFinal', False)

            # If not marked final originally, check if it has now become final
            if not is_final:
                if is_schedule_final(season, start_date, end_date, data):
                    is_final = True
                    entry['isFinal'] = True
                    _atomic_write_json(file_path, entry)

            if is_final or allow_stale:
                _memory_cache[mem_key] = entry
                safe_print(f"  [CACHE DISK HIT] Schedule {team} ({season} {start_date} to {end_date}) [Final={is_final}]")
                return data

            # For current in-progress week, check file modification / cachedAt age
            cached_at_str = entry.get('cachedAt')
            if cached_at_str:
                dt_cached = datetime.fromisoformat(cached_at_str.replace("Z", "+00:00")).replace(tzinfo=None)
                if (datetime.utcnow() - dt_cached) < timedelta(hours=CURRENT_WEEK_TTL_HOURS):
                    _memory_cache[mem_key] = entry
                    safe_print(f"  [CACHE DISK FRESH] Schedule {team} ({season} {start_date} to {end_date})")
                    return data
                else:
                    safe_print(f"  [CACHE STALE] Schedule {team} ({season} {start_date} to {end_date}) - re-fetching")
                    return None
        except Exception as e:
            safe_print(f"  [CACHE READ ERROR] {file_path}: {e}")

    return None

def invalidate_schedule_window(season, start_date, end_date, include_final=False):
    """Remove cached schedule files for a specific (season, start_date, end_date) window."""
    folder_path, _ = _schedule_folder_and_file("placeholder", season, start_date, end_date)
    removed = 0
    if os.path.exists(folder_path):
        for fname in os.listdir(folder_path):
            if not fname.endswith('.json'):
                continue
            fpath = os.path.join(folder_path, fname)
            if not include_final:
                try:
                    with open(fpath, 'r', encoding='utf-8') as f:
                        entry = json.load(f)
                    if entry.get('isFinal'):
                        continue
                except Exception:
                    pass
            try:
                os.remove(fpath)
                removed += 1
            except Exception:
                pass
    # Also clear matching entries from memory cache
    prefix = f"sched:{season}:{start_date}:{end_date}:"
    for k in [k for k in _memory_cache.keys() if k.startswith(prefix)]:
        if include_final or not _memory_cache[k].get('isFinal'):
            del _memory_cache[k]
    return removed

def save_cached_schedule(team, season, start_date, end_date, games):
    if not team or games is None:
        return

    is_final = is_schedule_final(season, start_date, end_date, games)
    entry = {
        "cachedAt": datetime.utcnow().isoformat() + "Z",
        "season": str(season),
        "team": team,
        "startDate": start_date or None,
        "endDate": end_date or None,
        "isFinal": is_final,
        "data": games
    }

    mem_key = f"sched:{season}:{start_date}:{end_date}:{clean_team_slug(team)}"
    _memory_cache[mem_key] = entry

    _, file_path = _schedule_folder_and_file(team, season, start_date, end_date)
    _atomic_write_json(file_path, entry)
    safe_print(f"  [CACHE SAVED] Schedule {team} ({season} {start_date} to {end_date}) [Final={is_final}]")

# ── Tournament Caching ────────────────────────────────────────

def get_cached_tournament(season, slug, allow_stale=False):
    clean_slug = clean_team_slug(slug)
    mem_key = f"tourn:{season}:{clean_slug}"
    if mem_key in _memory_cache:
        mem_entry = _memory_cache[mem_key]
        if mem_entry.get('isFinal') or allow_stale:
            return mem_entry.get('data')
        cached_at = mem_entry.get('cachedAt')
        if cached_at:
            try:
                dt_cached = datetime.fromisoformat(cached_at.replace("Z", "+00:00")).replace(tzinfo=None)
                if (datetime.utcnow() - dt_cached) < timedelta(hours=CURRENT_WEEK_TTL_HOURS):
                    return mem_entry.get('data')
            except Exception:
                pass

    file_path = os.path.join(TOURNAMENTS_DIR, f"{season}_{clean_slug}.json")
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                entry = json.load(f)
            data = entry.get('data')
            is_final = entry.get('isFinal', False)
            if not data:
                return None
            if is_final or allow_stale:
                _memory_cache[mem_key] = entry
                safe_print(f"  [CACHE DISK HIT] Tournament {season} {slug} [Final={is_final}]")
                return data

            cached_at_str = entry.get('cachedAt')
            if cached_at_str:
                dt_cached = datetime.fromisoformat(cached_at_str.replace("Z", "+00:00")).replace(tzinfo=None)
                if (datetime.utcnow() - dt_cached) < timedelta(hours=CURRENT_WEEK_TTL_HOURS):
                    _memory_cache[mem_key] = entry
                    safe_print(f"  [CACHE DISK FRESH] Tournament {season} {slug}")
                    return data
        except Exception as e:
            safe_print(f"  [CACHE READ ERROR] {file_path}: {e}")

    return None

def save_cached_tournament(season, slug, tourn_data):
    if not tourn_data:
        return
    clean_slug = clean_team_slug(slug)
    is_final = bool(tourn_data.get('isFinal'))
    entry = {
        "cachedAt": datetime.utcnow().isoformat() + "Z",
        "season": str(season),
        "slug": str(slug),
        "isFinal": is_final,
        "data": tourn_data
    }
    mem_key = f"tourn:{season}:{clean_slug}"
    _memory_cache[mem_key] = entry
    file_path = os.path.join(TOURNAMENTS_DIR, f"{season}_{clean_slug}.json")
    _atomic_write_json(file_path, entry)
    safe_print(f"  [CACHE SAVED] Tournament {season} {slug} [Final={is_final}]")

def invalidate_cached_tournament(season, slug, include_final=False):
    clean_slug = clean_team_slug(slug)
    mem_key = f"tourn:{season}:{clean_slug}"
    file_path = os.path.join(TOURNAMENTS_DIR, f"{season}_{clean_slug}.json")
    if os.path.exists(file_path):
        if not include_final:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    entry = json.load(f)
                if entry.get('isFinal'):
                    return False
            except Exception:
                pass
        try:
            os.remove(file_path)
        except Exception:
            pass
    if mem_key in _memory_cache:
        if include_final or not _memory_cache[mem_key].get('isFinal'):
            del _memory_cache[mem_key]
    return True

def get_cached_tournament_summaries(season):
    """Return a dict mapping slug -> summary metadata for all cached tournaments in a season."""
    result = {}
    prefix = f"{season}_"
    if not os.path.exists(TOURNAMENTS_DIR):
        return result

    for fname in os.listdir(TOURNAMENTS_DIR):
        if not (fname.startswith(prefix) and fname.endswith('.json')):
            continue
        file_path = os.path.join(TOURNAMENTS_DIR, fname)
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                entry = json.load(f)
            data = entry.get('data') or {}
            slug = entry.get('slug') or data.get('slug')
            if slug:
                result[slug] = {
                    "cached": True,
                    "isFinal": bool(entry.get('isFinal') or data.get('isFinal')),
                    "dateRange": data.get('dateRange') or '',
                    "shortDateRange": data.get('shortDateRange') or '',
                    "champion": data.get('champion'),
                    "noTournament": bool(data.get('noTournament')),
                    "matchCount": len(data.get('matches') or []),
                }
        except Exception as e:
            safe_print(f"  [CACHE READ ERROR] {file_path}: {e}")
    return result

# ── Admin & Status ───────────────────────────────────────────

def get_cache_stats():
    poll_files = [f for f in os.listdir(POLLS_DIR) if f.endswith('.json')] if os.path.exists(POLLS_DIR) else []
    tournament_files = [f for f in os.listdir(TOURNAMENTS_DIR) if f.endswith('.json')] if os.path.exists(TOURNAMENTS_DIR) else []
    
    schedule_counts = {}
    total_schedule_files = 0
    if os.path.exists(SCHEDULES_DIR):
        for sub in os.listdir(SCHEDULES_DIR):
            sub_path = os.path.join(SCHEDULES_DIR, sub)
            if os.path.isdir(sub_path):
                files = [f for f in os.listdir(sub_path) if f.endswith('.json')]
                schedule_counts[sub] = len(files)
                total_schedule_files += len(files)

    return {
        "pollsCount": len(poll_files),
        "pollFiles": sorted(poll_files),
        "tournamentsCount": len(tournament_files),
        "tournamentFiles": sorted(tournament_files),
        "scheduleBuckets": schedule_counts,
        "totalScheduleFiles": total_schedule_files,
        "memoryCacheEntries": len(_memory_cache)
    }

def clear_cache(cache_type=None, season=None, week=None):
    cleared = 0
    global _memory_cache
    _memory_cache.clear()

    if cache_type in (None, 'polls'):
        if os.path.exists(POLLS_DIR):
            for f in os.listdir(POLLS_DIR):
                if f.endswith('.json'):
                    if season and not f.startswith(str(season)):
                        continue
                    if week and f"{season}_{week}.json" != f:
                        continue
                    os.remove(os.path.join(POLLS_DIR, f))
                    cleared += 1

    if cache_type in (None, 'tournaments'):
        if os.path.exists(TOURNAMENTS_DIR):
            for f in os.listdir(TOURNAMENTS_DIR):
                if f.endswith('.json'):
                    if season and not f.startswith(str(season)):
                        continue
                    os.remove(os.path.join(TOURNAMENTS_DIR, f))
                    cleared += 1

    if cache_type in (None, 'schedules'):
        if os.path.exists(SCHEDULES_DIR):
            for sub in os.listdir(SCHEDULES_DIR):
                if season and not sub.startswith(str(season)):
                    continue
                sub_path = os.path.join(SCHEDULES_DIR, sub)
                if os.path.isdir(sub_path):
                    for f in os.listdir(sub_path):
                        if f.endswith('.json'):
                            os.remove(os.path.join(sub_path, f))
                            cleared += 1
                    try:
                        os.rmdir(sub_path)
                    except Exception:
                        pass

    return cleared
