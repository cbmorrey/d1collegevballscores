import os
import json
import re
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from urllib.parse import urlparse
import scraper
import cache
import tournament_scraper

def safe_print(msg):
    try:
        print(msg)
    except Exception:
        pass

app = Flask(__name__, static_folder='../public')
CORS(app)

PORT = 8080
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SCHOOLS_FILE = os.path.join(ROOT_DIR, 'schools.json')

def get_schools_db():
    if os.path.exists(SCHOOLS_FILE):
        try:
            with open(SCHOOLS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {"schools": {}}

def save_schools_db(db):
    with open(SCHOOLS_FILE, 'w', encoding='utf-8') as f:
        json.dump(db, f, indent=4)

def format_date_range(s_dt, e_dt):
    if not s_dt or not e_dt:
        return ""
    return f"{s_dt.strftime('%b')} {s_dt.day} - {e_dt.strftime('%b')} {e_dt.day}, {e_dt.year}"

@app.route('/api/poll', methods=['GET'])
def api_poll():
    season = request.args.get('season', '2025')
    week = request.args.get('week', 'final')
    try:
        data = scraper.scrape_avca(season, week)
        date_range_label = "N/A (Preseason)"
        if data.get('weekStartDate') and data.get('weekEndDate'):
            try:
                s = datetime.strptime(data['weekStartDate'], "%Y-%m-%d")
                e = datetime.strptime(data['weekEndDate'], "%Y-%m-%d")
                date_range_label = format_date_range(s, e)
            except Exception:
                pass
                
        # Calculate next week's slate window
        next_week_key = None
        next_week_label = None
        next_start_date = None
        next_end_date = None
        next_range_label = ""
        
        if week == 'final':
            next_range_label = "Season Completed"
        elif week == 'preseason':
            w1 = scraper.scrape_avca(season, 'week-1')
            if w1.get('weekStartDate') and w1.get('weekEndDate'):
                next_week_key = "week-1"
                next_week_label = "Week 1"
                next_start_date = w1.get('weekStartDate')
                next_end_date = w1.get('weekEndDate')
                s_w1 = datetime.strptime(next_start_date, "%Y-%m-%d")
                e_w1 = datetime.strptime(next_end_date, "%Y-%m-%d")
                next_range_label = format_date_range(s_w1, e_w1)
        else:
            m_wk = re.match(r'week-(\d+)', week)
            if m_wk and data.get('weekStartDate') and data.get('weekEndDate'):
                num = int(m_wk.group(1))
                next_week_key = f"week-{num + 1}"
                next_week_label = f"Week {num + 1}"
                s_dt = datetime.strptime(data['weekStartDate'], "%Y-%m-%d") + timedelta(days=7)
                e_dt = datetime.strptime(data['weekEndDate'], "%Y-%m-%d") + timedelta(days=7)
                next_start_date = s_dt.strftime("%Y-%m-%d")
                next_end_date = e_dt.strftime("%Y-%m-%d")
                next_range_label = format_date_range(s_dt, e_dt)
                
        return jsonify({
            "season": season,
            "week": week,
            "pollDate": data.get('pollTitle'),
            "weekStartDate": data.get('weekStartDate'),
            "weekEndDate": data.get('weekEndDate'),
            "weekDateRange": date_range_label,
            "nextWeek": next_week_key,
            "nextWeekLabel": next_week_label,
            "nextWeekStartDate": next_start_date,
            "nextWeekEndDate": next_end_date,
            "nextWeekDateRange": next_range_label,
            "rankings": data.get('rankings', [])
        })
    except Exception as e:
        safe_print(f"  [ERROR] Poll scraping: {e}")
        return jsonify({"error": f"Poll scraping failed: {e}"}), 500

@app.route('/api/scores', methods=['GET'])
def api_scores():
    team = request.args.get('team', '')
    season = request.args.get('season', '2025')
    start_date = request.args.get('startDate', '')
    end_date = request.args.get('endDate', '')
    
    if not team:
        return jsonify({"error": "Missing required parameter: team"}), 400
        
    db = get_schools_db()
    school_entry = db.get("schools", {}).get(team)
    
    if not school_entry:
        return jsonify({
            "team": team,
            "knownSchool": False,
            "scheduleUrl": None,
            "games": []
        })
        
    # Standardize url format just in case
    base_url = school_entry.get("scheduleUrl", "").rstrip('/')
    season_slug = season
    if school_entry.get("seasonFormat") == "YYYY-YY" or team == "Georgia Tech" or "ramblinwreck.com" in base_url:
        if '-' not in season and len(season) == 4 and season.isdigit():
            next_yy = str((int(season) + 1) % 100).zfill(2)
            season_slug = f"{season}-{next_yy}"
    schedule_url = f"{base_url}/{season_slug}"
    
    try:
        games = scraper.scrape_schedule(schedule_url, season, start_date, end_date, team_name=team)
        safe_print(f"  [SCORES] {team} - {len(games)} games in range.")
        return jsonify({
            "team": team,
            "season": season,
            "scheduleUrl": schedule_url,
            "knownSchool": True,
            "games": games
        })
    except Exception as e:
        safe_print(f"  [ERROR] Scores for {team} : {e}")
        return jsonify({
            "team": team,
            "season": season,
            "scheduleUrl": schedule_url,
            "knownSchool": True,
            "error": f"Schedule scraping failed: {e}",
            "games": []
        })

@app.route('/api/slate', methods=['GET'])
def api_slate():
    season = request.args.get('season', '2025')
    week = request.args.get('week', 'preseason')
    start_date = request.args.get('startDate', '')
    end_date = request.args.get('endDate', '')
    
    try:
        db = get_schools_db()
        schools_dict = db.get("schools", {})
        
        poll_data = scraper.scrape_avca(season, week)
        rankings = poll_data.get('rankings', [])
        
        next_week_key = None
        next_week_label = ""
        date_range_label = ""
        
        if not start_date or not end_date:
            if week == 'final':
                return jsonify({
                    "season": season,
                    "week": week,
                    "nextWeek": None,
                    "nextWeekLabel": None,
                    "slateStartDate": None,
                    "slateEndDate": None,
                    "slateDateRange": "Season Completed",
                    "matches": []
                })
            elif week == 'preseason':
                w1 = scraper.scrape_avca(season, 'week-1')
                start_date = w1.get('weekStartDate')
                end_date = w1.get('weekEndDate')
                next_week_key = "week-1"
                next_week_label = "Week 1"
                if start_date and end_date:
                    s = datetime.strptime(start_date, "%Y-%m-%d")
                    e = datetime.strptime(end_date, "%Y-%m-%d")
                    date_range_label = format_date_range(s, e)
            else:
                m_wk = re.match(r'week-(\d+)', week)
                if m_wk and poll_data.get('weekStartDate') and poll_data.get('weekEndDate'):
                    num = int(m_wk.group(1))
                    next_week_key = f"week-{num + 1}"
                    next_week_label = f"Week {num + 1}"
                    s_dt = datetime.strptime(poll_data['weekStartDate'], "%Y-%m-%d") + timedelta(days=7)
                    e_dt = datetime.strptime(poll_data['weekEndDate'], "%Y-%m-%d") + timedelta(days=7)
                    start_date = s_dt.strftime("%Y-%m-%d")
                    end_date = e_dt.strftime("%Y-%m-%d")
                    date_range_label = format_date_range(s_dt, e_dt)
        else:
            try:
                s = datetime.strptime(start_date, "%Y-%m-%d")
                e = datetime.strptime(end_date, "%Y-%m-%d")
                date_range_label = format_date_range(s, e)
            except Exception:
                date_range_label = f"{start_date} - {end_date}"

        matches = scraper.build_upcoming_slate(rankings, season, start_date, end_date, schools_dict)
        safe_print(f"  [SLATE] {season} {week} -> {len(matches)} matches for {start_date} to {end_date}")
        
        return jsonify({
            "season": season,
            "week": week,
            "nextWeek": next_week_key,
            "nextWeekLabel": next_week_label,
            "slateStartDate": start_date,
            "slateEndDate": end_date,
            "slateDateRange": date_range_label,
            "matches": matches
        })
    except Exception as e:
        safe_print(f"  [ERROR] Slate API: {e}")
        return jsonify({"error": f"Slate building failed: {e}", "matches": []}), 500

@app.route('/api/seasons', methods=['GET'])
def api_seasons():
    return jsonify({
        "seasons": [
            {"value": "2026", "label": "2026 Season"},
            {"value": "2025", "label": "2025 Season"},
            {"value": "2024", "label": "2024 Season"},
            {"value": "2023", "label": "2023 Season"},
            {"value": "2022", "label": "2022 Season"}
        ]
    })

@app.route('/api/weeks', methods=['GET'])
def api_weeks():
    season = request.args.get('season', '2026')
    cached_dates = cache.get_cached_poll_dates(season)
    base_weeks = [
        {"value": "preseason", "label": "Preseason"},
        {"value": "week-1", "label": "Week 1"},
        {"value": "week-2", "label": "Week 2"},
        {"value": "week-3", "label": "Week 3"},
        {"value": "week-4", "label": "Week 4"},
        {"value": "week-5", "label": "Week 5"},
        {"value": "week-6", "label": "Week 6"},
        {"value": "week-7", "label": "Week 7"},
        {"value": "week-8", "label": "Week 8"},
        {"value": "week-9", "label": "Week 9"},
        {"value": "week-10", "label": "Week 10"},
        {"value": "week-11", "label": "Week 11"},
        {"value": "week-12", "label": "Week 12"},
        {"value": "week-13", "label": "Week 13"},
        {"value": "week-14", "label": "Week 14"},
        {"value": "week-15", "label": "Week 15"},
        {"value": "final", "label": "Final"}
    ]
    weeks = []
    for w in base_weeks:
        val = w["value"]
        base_label = w["label"]
        is_cached = val in cached_dates
        poll_date = cached_dates.get(val)
        label = f"{base_label} ({poll_date})" if poll_date else base_label
        weeks.append({
            "value": val,
            "label": label,
            "baseLabel": base_label,
            "pollDate": poll_date,
            "cached": is_cached
        })
    return jsonify({
        "season": season,
        "weeks": weeks
    })

@app.route('/api/tournaments', methods=['GET'])
def api_tournaments():
    season = request.args.get('season', '2026')
    try:
        items = tournament_scraper.list_tournaments_for_season(season)
        return jsonify({
            "season": season,
            "tournaments": items
        })
    except Exception as e:
        safe_print(f"  [ERROR] Tournaments list API: {e}")
        return jsonify({"error": f"Failed to list tournaments: {e}", "tournaments": []}), 500

@app.route('/api/tournament', methods=['GET'])
def api_tournament():
    season = request.args.get('season', '2026')
    slug = request.args.get('slug', 'ncaa')
    force = request.args.get('force', '').lower() == 'true'
    try:
        data = tournament_scraper.scrape_tournament(season, slug, force=force)
        return jsonify(data)
    except Exception as e:
        safe_print(f"  [ERROR] Tournament API ({season} {slug}): {e}")
        return jsonify({"error": f"Tournament scraping failed: {e}"}), 500

@app.route('/api/add-school', methods=['POST'])
def api_add_school():
    data = request.json or {}
    name = data.get("name")
    schedule_url = data.get("scheduleUrl")
    
    if not name or not schedule_url:
        return jsonify({"error": "Missing name or scheduleUrl"}), 400
        
    try:
        parsed_uri = urlparse(schedule_url)
        domain = parsed_uri.netloc.replace('www.', '')
        
        db = get_schools_db()
        if "schools" not in db:
            db["schools"] = {}
            
        db["schools"][name] = {
            "domain": domain,
            "scheduleUrl": schedule_url
        }
        
        save_schools_db(db)
        safe_print(f"  [DB] Saved: {name} -> {schedule_url}")
        
        return jsonify({
            "success": True,
            "name": name,
            "scheduleUrl": schedule_url
        })
    except Exception as e:
        return jsonify({"error": f"Failed to save school: {e}"}), 500

@app.route('/api/cache/status', methods=['GET'])
def api_cache_status():
    try:
        stats = cache.get_cache_stats()
        return jsonify({"success": True, "stats": stats})
    except Exception as e:
        return jsonify({"error": f"Failed to get cache stats: {e}"}), 500

@app.route('/api/cache/clear', methods=['POST'])
def api_cache_clear():
    try:
        data = request.json or {}
        cache_type = data.get('type')  # 'polls', 'schedules', or None (both)
        season = data.get('season')
        week = data.get('week')
        cleared_count = cache.clear_cache(cache_type=cache_type, season=season, week=week)
        return jsonify({"success": True, "clearedFiles": cleared_count})
    except Exception as e:
        return jsonify({"error": f"Failed to clear cache: {e}"}), 500

# Catch-all for serving static frontend files
@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_static(path):
    if path != "" and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    else:
        # Default to index.html for SPA if needed, or just root
        return send_from_directory(app.static_folder, 'index.html')

if __name__ == '__main__':
    safe_print("==========================================")
    safe_print("  D1 Volleyball Scores Dashboard (Python)")
    safe_print(f"  Starting on http://0.0.0.0:{PORT}")
    safe_print("==========================================")
    app.run(host='0.0.0.0', port=PORT, debug=True, use_reloader=False)
