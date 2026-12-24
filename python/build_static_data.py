"""
Build static JSON bundles under public/data/ from the durable cache/,
and optionally scrape a specific (season, week) or auto-refresh active weeks
for GitHub Actions + Cloudflare Pages static hosting.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

# Ensure local imports resolve regardless of working directory
THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

import cache
import scraper
import tournament_scraper

ROOT_DIR = os.path.abspath(os.path.join(THIS_DIR, '..'))
SCHOOLS_FILE = os.path.join(ROOT_DIR, 'schools.json')
PUBLIC_DATA_DIR = os.path.join(ROOT_DIR, 'public', 'data')

SEASONS = [
    {"value": "2026", "label": "2026 Season"},
    {"value": "2025", "label": "2025 Season"},
    {"value": "2024", "label": "2024 Season"},
    {"value": "2023", "label": "2023 Season"},
    {"value": "2022", "label": "2022 Season"},
]

BASE_WEEKS = [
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
    {"value": "final", "label": "Final"},
]

WEEK_ORDER = [w["value"] for w in BASE_WEEKS]


def load_schools_db():
    if os.path.exists(SCHOOLS_FILE):
        with open(SCHOOLS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f).get("schools", {})
    return {}


def resolve_schedule_url(team_name, school_entry, season):
    base_url = school_entry.get("scheduleUrl", "").rstrip('/')
    season_slug = str(season)
    if (
        school_entry.get("seasonFormat") == "YYYY-YY"
        or team_name == "Georgia Tech"
        or "ramblinwreck.com" in base_url
        or "miamihurricanes.com" in base_url
    ):
        if '-' not in season_slug and len(season_slug) == 4 and season_slug.isdigit():
            next_yy = str((int(season_slug) + 1) % 100).zfill(2)
            season_slug = f"{season_slug}-{next_yy}"
    return f"{base_url}/{season_slug}"


def format_date_range(s_dt, e_dt):
    if not s_dt or not e_dt:
        return ""
    return f"{s_dt.strftime('%b')} {s_dt.day} - {e_dt.strftime('%b')} {e_dt.day}, {e_dt.year}"


def compute_poll_response(season, week, poll_data, offline_only=False):
    date_range_label = "N/A (Preseason)"
    if poll_data.get('weekStartDate') and poll_data.get('weekEndDate'):
        try:
            s = datetime.strptime(poll_data['weekStartDate'], "%Y-%m-%d")
            e = datetime.strptime(poll_data['weekEndDate'], "%Y-%m-%d")
            date_range_label = format_date_range(s, e)
        except Exception:
            pass

    next_week_key = None
    next_week_label = None
    next_start_date = None
    next_end_date = None
    next_range_label = ""

    if week == 'final':
        next_range_label = "Season Completed"
    elif week == 'preseason':
        w1 = cache.get_cached_poll(season, 'week-1') if offline_only else scraper.scrape_avca(season, 'week-1')
        if w1 and w1.get('weekStartDate') and w1.get('weekEndDate'):
            next_week_key = "week-1"
            next_week_label = "Week 1"
            next_start_date = w1.get('weekStartDate')
            next_end_date = w1.get('weekEndDate')
            s_w1 = datetime.strptime(next_start_date, "%Y-%m-%d")
            e_w1 = datetime.strptime(next_end_date, "%Y-%m-%d")
            next_range_label = format_date_range(s_w1, e_w1)
    else:
        m_wk = re.match(r'week-(\d+)', week)
        if m_wk and poll_data.get('weekStartDate') and poll_data.get('weekEndDate'):
            num = int(m_wk.group(1))
            next_week_key = f"week-{num + 1}" if num < 15 else "final"
            next_week_label = f"Week {num + 1}" if num < 15 else "Postseason"
            s_dt = datetime.strptime(poll_data['weekStartDate'], "%Y-%m-%d") + timedelta(days=7)
            e_dt = datetime.strptime(poll_data['weekEndDate'], "%Y-%m-%d") + timedelta(days=7)
            next_start_date = s_dt.strftime("%Y-%m-%d")
            next_end_date = e_dt.strftime("%Y-%m-%d")
            next_range_label = format_date_range(s_dt, e_dt)

    return {
        "season": season,
        "week": week,
        "pollDate": poll_data.get('pollTitle'),
        "weekStartDate": poll_data.get('weekStartDate'),
        "weekEndDate": poll_data.get('weekEndDate'),
        "weekDateRange": date_range_label,
        "nextWeek": next_week_key,
        "nextWeekLabel": next_week_label,
        "nextWeekStartDate": next_start_date,
        "nextWeekEndDate": next_end_date,
        "nextWeekDateRange": next_range_label,
        "rankings": poll_data.get('rankings', []),
    }


def has_complete_schedule_cache(rankings, schools_db, season, start_date, end_date):
    """Return True if all known schools in rankings have a cached schedule file for (season, start_date, end_date)."""
    known_teams = [r['team'] for r in rankings if r.get('team') in schools_db]
    if not known_teams:
        return False
    for team in known_teams:
        _, fpath = cache._schedule_folder_and_file(team, season, start_date or '', end_date or '')
        if not os.path.exists(fpath):
            return False
    return True


def build_week_bundle(season, week, schools_db, offline_only=True, force=False):
    """
    Build the static JSON bundle for (season, week) and save to public/data/{season}/{week}.json.
    Returns True if bundle was built, False if missing required data.
    """
    poll_raw = cache.get_cached_poll(season, week) if offline_only else scraper.scrape_avca(season, week)
    if not poll_raw or not poll_raw.get('rankings'):
        return False

    poll_obj = compute_poll_response(season, week, poll_raw, offline_only=offline_only)
    rankings = poll_obj['rankings']

    wk_start = poll_obj.get('weekStartDate') or ''
    wk_end = poll_obj.get('weekEndDate') or ''
    slate_start = poll_obj.get('nextWeekStartDate') or ''
    slate_end = poll_obj.get('nextWeekEndDate') or ''

    if offline_only:
        # Only build a static bundle offline if both scores and slate caches are actually populated
        if not has_complete_schedule_cache(rankings, schools_db, season, wk_start, wk_end):
            return False
        if week != 'final' and slate_start and slate_end:
            if not has_complete_schedule_cache(rankings, schools_db, season, slate_start, slate_end):
                return False
    elif force:
        # Clear in-memory raw HTML cache and non-final schedule windows so live updates are fetched
        scraper.scrape_cache.clear()
        cache.invalidate_schedule_window(season, wk_start, wk_end, include_final=False)
        if slate_start and slate_end:
            cache.invalidate_schedule_window(season, slate_start, slate_end, include_final=False)

    scores_by_team = {}
    for r in rankings:
        team = r.get('team')
        if not team:
            continue
        school_entry = schools_db.get(team)
        if not school_entry:
            scores_by_team[team] = {
                "team": team,
                "knownSchool": False,
                "scheduleUrl": None,
                "games": [],
            }
            continue

        schedule_url = resolve_schedule_url(team, school_entry, season)
        games = scraper.scrape_schedule(
            schedule_url,
            season,
            wk_start,
            wk_end,
            team_name=team,
            allow_stale=offline_only,
            offline_only=offline_only,
        )
        scores_by_team[team] = {
            "team": team,
            "season": season,
            "scheduleUrl": schedule_url,
            "knownSchool": True,
            "games": games,
        }

    if week == 'final' or not slate_start or not slate_end:
        slate_matches = []
    else:
        slate_matches = scraper.build_upcoming_slate(
            rankings,
            season,
            slate_start,
            slate_end,
            schools_db,
            allow_stale=offline_only,
            offline_only=offline_only,
        )

    slate_obj = {
        "season": season,
        "week": week,
        "nextWeek": poll_obj.get('nextWeek'),
        "nextWeekLabel": poll_obj.get('nextWeekLabel'),
        "slateStartDate": slate_start or None,
        "slateEndDate": slate_end or None,
        "slateDateRange": poll_obj.get('nextWeekDateRange', ''),
        "matches": slate_matches,
    }

    # Bundle is final once its slate window (or week window for final poll) is in the past
    final_check_end = slate_end if (week != 'final' and slate_end) else wk_end
    bundle_is_final = cache.is_schedule_final(season, wk_start, final_check_end, slate_matches)

    bundle = {
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "season": season,
        "week": week,
        "isFinal": bundle_is_final,
        "poll": poll_obj,
        "scoresByTeam": scores_by_team,
        "slate": slate_obj,
    }

    out_path = os.path.join(PUBLIC_DATA_DIR, str(season), f"{week}.json")
    cache._atomic_write_json(out_path, bundle)
    print(f"  [STATIC BUNDLE] Wrote {out_path} ({len(rankings)} teams, {len(slate_matches)} slate matches, isFinal={bundle_is_final})")
    return True


def build_tournament_bundle(season, slug, offline_only=True, force=False):
    """
    Build static JSON bundle for a postseason tournament at public/data/{season}/tournaments/{slug}.json.
    """
    data = tournament_scraper.scrape_tournament(season, slug, force=force, offline_only=offline_only)
    if not data:
        return False

    bundle = dict(data)
    bundle["generatedAt"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    out_path = os.path.join(PUBLIC_DATA_DIR, str(season), "tournaments", f"{slug}.json")
    cache._atomic_write_json(out_path, bundle)
    print(f"  [TOURNAMENT BUNDLE] Wrote {out_path} (champ={bundle.get('champion')}, matches={len(bundle.get('matches', []))})")
    return True


def build_manifest():
    """Write public/data/manifest.json summarizing available seasons, cached dates, and ready bundles."""
    os.makedirs(PUBLIC_DATA_DIR, exist_ok=True)
    weeks_by_season = {}
    tournaments_by_season = {}

    for s in SEASONS:
        season = s["value"]
        cached_dates = cache.get_cached_poll_dates(season)
        season_weeks = []
        for w in BASE_WEEKS:
            val = w["value"]
            base_label = w["label"]
            bundle_path = os.path.join(PUBLIC_DATA_DIR, str(season), f"{val}.json")
            bundle_ready = os.path.exists(bundle_path)
            is_cached = val in cached_dates
            poll_date = cached_dates.get(val)
            label = f"{base_label} ({poll_date})" if poll_date else base_label
            season_weeks.append({
                "value": val,
                "label": label,
                "baseLabel": base_label,
                "pollDate": poll_date,
                "cached": is_cached,
                "bundleReady": bundle_ready,
            })
        weeks_by_season[season] = season_weeks

        tourn_items = tournament_scraper.list_tournaments_for_season(season)
        for t in tourn_items:
            t_path = os.path.join(PUBLIC_DATA_DIR, str(season), "tournaments", f"{t['slug']}.json")
            t["bundleReady"] = os.path.exists(t_path)
        tournaments_by_season[season] = tourn_items

    manifest = {
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "seasons": SEASONS,
        "weeksBySeason": weeks_by_season,
        "tournamentsBySeason": tournaments_by_season,
    }
    manifest_path = os.path.join(PUBLIC_DATA_DIR, 'manifest.json')
    cache._atomic_write_json(manifest_path, manifest)
    print(f"  [MANIFEST] Wrote {manifest_path}")
    return manifest


def rebuild_all_offline(schools_db):
    built_count = 0
    tourn_count = 0
    for s in SEASONS:
        season = s["value"]
        cached_dates = cache.get_cached_poll_dates(season)
        for week in WEEK_ORDER:
            if week in cached_dates:
                if build_week_bundle(season, week, schools_db, offline_only=True):
                    built_count += 1

        cached_tourns = cache.get_cached_tournament_summaries(season)
        for t_info in tournament_scraper.list_tournaments_for_season(season):
            slug = t_info["slug"]
            if slug in cached_tourns or not t_info["hasTournament"]:
                if build_tournament_bundle(season, slug, offline_only=True):
                    tourn_count += 1

    build_manifest()
    print(f"Offline static build complete: {built_count} week bundle(s), {tourn_count} tournament bundle(s) generated.")
    return built_count


def run_auto_refresh(schools_db):
    """
    Automatic cron logic for GitHub Actions:
    1. Find the latest cached week in the active season.
    2. If its upcoming slate window is still active (not final), force-refresh its live match scores.
    3. If today is past its upcoming slate end date, also attempt to scrape the next week's poll + schedules.
    """
    active_season = str(SEASONS[0]["value"])
    cached_dates = cache.get_cached_poll_dates(active_season)

    if not cached_dates:
        print(f"[AUTO] No cached weeks for {active_season}; attempting preseason...")
        build_week_bundle(active_season, "preseason", schools_db, offline_only=False, force=True)
        build_manifest()
        return

    # Find highest-index week that actually has a ready bundle (or cached poll)
    latest_week = None
    for wk in reversed(WEEK_ORDER):
        bundle_path = os.path.join(PUBLIC_DATA_DIR, active_season, f"{wk}.json")
        if os.path.exists(bundle_path) or wk in cached_dates:
            latest_week = wk
            break

    if not latest_week:
        return

    print(f"[AUTO] Latest tracked week for {active_season}: {latest_week}")
    poll_raw = cache.get_cached_poll(active_season, latest_week)
    poll_obj = compute_poll_response(active_season, latest_week, poll_raw, offline_only=True) if poll_raw else {}

    # 1. Refresh current latest week if its bundle isn't final yet
    bundle_path = os.path.join(PUBLIC_DATA_DIR, active_season, f"{latest_week}.json")
    needs_refresh = True
    if os.path.exists(bundle_path):
        try:
            with open(bundle_path, 'r', encoding='utf-8') as f:
                existing = json.load(f)
            if existing.get('isFinal'):
                needs_refresh = False
        except Exception:
            pass

    if needs_refresh:
        print(f"[AUTO] Refreshing in-progress bundle: {active_season} {latest_week}")
        build_week_bundle(active_season, latest_week, schools_db, offline_only=False, force=True)

    # 2. Check if it's time to check for the NEXT week's poll
    next_end_str = poll_obj.get('nextWeekEndDate')
    idx = WEEK_ORDER.index(latest_week)
    if idx + 1 < len(WEEK_ORDER) and next_end_str:
        try:
            next_end_dt = datetime.strptime(next_end_str, "%Y-%m-%d").date()
            if datetime.now(timezone.utc).date() > next_end_dt:
                candidate_week = WEEK_ORDER[idx + 1]
                print(f"[AUTO] Checking if new poll is published for {active_season} {candidate_week}...")
                if build_week_bundle(active_season, candidate_week, schools_db, offline_only=False, force=False):
                    print(f"[AUTO] Successfully published new week: {active_season} {candidate_week}")
                else:
                    print(f"[AUTO] {active_season} {candidate_week} poll not published yet.")
        except ValueError:
            pass

    # 3. Postseason auto-refresh (mid-November through December)
    today_utc = datetime.now(timezone.utc).date()
    if (today_utc.month == 11 and today_utc.day >= 17) or today_utc.month == 12:
        for t_info in tournament_scraper.list_tournaments_for_season(active_season):
            slug = t_info["slug"]
            if slug == "ncaa" and today_utc.month == 11 and today_utc.day < 29:
                continue
            if slug != "ncaa" and today_utc.month == 12 and today_utc.day > 2 and t_info.get("isFinal"):
                continue
            if not t_info.get("isFinal"):
                try:
                    build_tournament_bundle(active_season, slug, offline_only=False, force=True)
                except Exception as e:
                    print(f"[AUTO] Tournament refresh skipped for {active_season} {slug}: {e}")

    build_manifest()


def _scrape_target_tournaments(season, target_slug, force=False):
    valid_slugs = {t["slug"] for t in tournament_scraper.list_tournaments_for_season(season)}
    if target_slug == "all":
        ok_any = False
        for s in [t["slug"] for t in tournament_scraper.list_tournaments_for_season(season)]:
            if build_tournament_bundle(season, s, offline_only=False, force=force):
                ok_any = True
        return ok_any

    if target_slug not in valid_slugs:
        print(f"Invalid tournament slug: {target_slug}", file=sys.stderr)
        sys.exit(1)
    return build_tournament_bundle(season, target_slug, offline_only=False, force=force)


def main():
    parser = argparse.ArgumentParser(description="Scrape and/or build static JSON data bundles.")
    parser.add_argument("--season", help="Season year (e.g. 2026)")
    parser.add_argument("--week", help="Poll week (e.g. preseason, week-12, final, or tourn:<slug>)")
    parser.add_argument("--tournament", help="Tournament slug (e.g. ncaa, big-ten, sec, all)")
    parser.add_argument("--force", action="store_true", help="Force re-fetch of non-final scores")
    parser.add_argument("--auto", action="store_true", help="Auto-refresh active week/postseason and check for newly released poll")
    args = parser.parse_args()

    schools_db = load_schools_db()
    try:
        if args.auto:
            rebuild_all_offline(schools_db)
            run_auto_refresh(schools_db)
        elif args.season and (args.tournament or (args.week and args.week.startswith("tourn:"))):
            if args.season not in {s["value"] for s in SEASONS}:
                print(f"Invalid season: {args.season}", file=sys.stderr)
                sys.exit(1)
            t_slug = args.tournament or args.week.split(":", 1)[1]
            rebuild_all_offline(schools_db)
            ok = _scrape_target_tournaments(args.season, t_slug, force=args.force)
            build_manifest()
            if not ok:
                print(f"No tournament data available yet for {args.season} {t_slug}.", file=sys.stderr)
                sys.exit(2)
        elif args.season and args.week:
            if args.season not in {s["value"] for s in SEASONS}:
                print(f"Invalid season: {args.season}", file=sys.stderr)
                sys.exit(1)
            if args.week not in set(WEEK_ORDER):
                print(f"Invalid week: {args.week}", file=sys.stderr)
                sys.exit(1)
            # First ensure existing cached bundles are intact, then scrape/build target week
            rebuild_all_offline(schools_db)
            ok = build_week_bundle(args.season, args.week, schools_db, offline_only=False, force=args.force)
            build_manifest()
            if not ok:
                print(f"No AVCA poll data available yet for {args.season} {args.week}.", file=sys.stderr)
                sys.exit(2)
        else:
            rebuild_all_offline(schools_db)
    finally:
        scraper.close_browser()


if __name__ == "__main__":
    main()
