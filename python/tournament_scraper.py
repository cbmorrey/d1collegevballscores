"""
Postseason Tournament Scraper & Single-Elimination Bracket Builder
Supports:
  1. 64-team NCAA Division I Women's Volleyball Championship (2022–present)
     via official NCAA.com SSR __NUXT_DATA__ bracket payloads.
  2. Power 4 & Multi-Bid Conference Single-Elimination Tournaments (2022–present)
     via NCAA scoreboard feeds + graph-based single-elimination bracket reconstruction,
     with informational Automatic Qualifier summaries for conferences without tournaments.
"""

import json
import re
from datetime import date, datetime, timedelta
import requests
from bs4 import BeautifulSoup

import cache
import scraper

NCAA_BRACKET_URL = "https://www.ncaa.com/brackets/volleyball-women/d1/{season}"
NCAA_SCOREBOARD_API = "https://ncaa-api.henrygd.me/scoreboard/volleyball-women/d1/{year}/{month:02d}/{day:02d}"

# Per-process memoization of daily November scoreboards: { "YYYY-MM-DD": games_list }
_daily_scoreboard_mem = {}

# Power 4 & Multi-Bid Conference Registry
CONFERENCE_REGISTRY = [
    {
        "slug": "big-ten",
        "conferenceSeo": "big-ten",
        "name": "Big Ten",
        "fullTitle": "Big Ten Volleyball Tournament",
        "category": "Power 4",
        "minTournamentYear": 2026,
        "noTournamentNote": "Prior to 2026, the Big Ten did not hold a postseason volleyball tournament; the regular-season champion earned the NCAA automatic bid.",
    },
    {
        "slug": "sec",
        "conferenceSeo": "sec",
        "name": "SEC",
        "fullTitle": "SEC Volleyball Tournament",
        "category": "Power 4",
        "minTournamentYear": 2025,
        "noTournamentNote": "From 2022–2024, the SEC did not hold a postseason volleyball tournament; the regular-season champion earned the NCAA automatic bid.",
    },
    {
        "slug": "big-east",
        "conferenceSeo": "big-east",
        "name": "BIG EAST",
        "fullTitle": "BIG EAST Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2022,
    },
    {
        "slug": "big-west",
        "conferenceSeo": "big-west",
        "name": "Big West",
        "fullTitle": "Big West Women's Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2023,
        "noTournamentNote": "The Big West inaugurated its postseason women's volleyball tournament in 2023; in 2022 the regular-season champion earned the automatic bid.",
    },
    {
        "slug": "american",
        "conferenceSeo": "american",
        "name": "American",
        "fullTitle": "American Athletic Conference Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2024,
        "noTournamentNote": "From 2021–2023, the American Athletic Conference did not hold a postseason volleyball tournament; the tournament returned in 2024.",
    },
    {
        "slug": "sun-belt",
        "conferenceSeo": "sun-belt",
        "name": "Sun Belt",
        "fullTitle": "Sun Belt Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2022,
    },
    {
        "slug": "mountain-west",
        "conferenceSeo": "mountain-west",
        "name": "Mountain West",
        "fullTitle": "Mountain West Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2022,
    },
    {
        "slug": "mvc",
        "conferenceSeo": "mvc",
        "name": "Missouri Valley",
        "fullTitle": "MVC Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2022,
    },
    {
        "slug": "cusa",
        "conferenceSeo": "cusa",
        "name": "Conference USA",
        "fullTitle": "Conference USA Volleyball Championship",
        "category": "Multi-Bid",
        "minTournamentYear": 2022,
    },
    {
        "slug": "acc",
        "conferenceSeo": "acc",
        "name": "ACC",
        "fullTitle": "ACC Women's Volleyball (Regular-Season AQ)",
        "category": "Power 4",
        "minTournamentYear": None,
        "noTournamentNote": "The ACC does not hold a postseason women's volleyball tournament; its NCAA automatic qualifier is determined by regular-season conference standings.",
    },
    {
        "slug": "big-12",
        "conferenceSeo": "big-12",
        "name": "Big 12",
        "fullTitle": "Big 12 Women's Volleyball (Regular-Season AQ)",
        "category": "Power 4",
        "minTournamentYear": None,
        "noTournamentNote": "The Big 12 does not hold a postseason women's volleyball tournament; its NCAA automatic qualifier is determined by regular-season conference standings.",
    },
    {
        "slug": "wcc",
        "conferenceSeo": "wcc",
        "name": "WCC",
        "fullTitle": "West Coast Conference Women's Volleyball (Regular-Season AQ)",
        "category": "Multi-Bid",
        "minTournamentYear": None,
        "noTournamentNote": "The West Coast Conference does not hold a postseason women's volleyball tournament; its NCAA automatic qualifier is determined by regular-season conference standings.",
    },
]

CONF_BY_SLUG = {c["slug"]: c for c in CONFERENCE_REGISTRY}

NCAA_ROUND_LABELS = {
    1: "First Round",
    2: "Second Round",
    3: "Sweet 16",
    4: "Elite 8",
    5: "National Semifinals",
    6: "National Championship",
}


def list_tournaments_for_season(season):
    """Return ordered metadata list of NCAA + Conference tournaments for a given season."""
    s_year = int(str(season).split('-')[0])
    summaries = cache.get_cached_tournament_summaries(season)

    items = []

    # 1. NCAA Championship entry
    ncaa_sum = summaries.get("ncaa", {})
    ncaa_date = ncaa_sum.get("shortDateRange")
    ncaa_champ = ncaa_sum.get("champion")
    ncaa_label = "NCAA Championship (64 Teams)"
    if ncaa_date:
        ncaa_label = f"NCAA Championship ({ncaa_date})"
    items.append({
        "slug": "ncaa",
        "type": "ncaa",
        "name": "NCAA Championship",
        "category": "National",
        "hasTournament": True,
        "label": ncaa_label,
        "cached": bool(ncaa_sum.get("cached")),
        "isFinal": bool(ncaa_sum.get("isFinal")),
        "dateRange": ncaa_sum.get("dateRange") or "",
        "shortDateRange": ncaa_date or "",
        "champion": ncaa_champ,
    })

    # 2. Conference entries
    for conf in CONFERENCE_REGISTRY:
        slug = conf["slug"]
        min_yr = conf.get("minTournamentYear")
        has_tourn = (min_yr is not None) and (s_year >= min_yr)
        csum = summaries.get(slug, {})
        short_dr = csum.get("shortDateRange") or ""
        champ = csum.get("champion")

        base_name = conf["name"]
        if not has_tourn:
            label = f"{base_name} (Regular-Season AQ)"
        elif short_dr and champ:
            label = f"{base_name} ({short_dr} · {champ})"
        elif short_dr:
            label = f"{base_name} ({short_dr})"
        else:
            label = base_name

        items.append({
            "slug": slug,
            "type": "conference",
            "name": base_name,
            "fullTitle": conf["fullTitle"],
            "category": conf["category"],
            "hasTournament": has_tourn,
            "label": label,
            "cached": bool(csum.get("cached")),
            "isFinal": bool(csum.get("isFinal")),
            "dateRange": csum.get("dateRange") or "",
            "shortDateRange": short_dr,
            "champion": champ,
        })

    return items


# ── AVCA Rank Overlay ─────────────────────────────────────────

TEAM_ALIASES = {
    "pitt": "pittsburgh",
    "pittsburgh": "pittsburgh",
    "usc": "southern california",
    "southern california": "southern california",
    "penn st.": "penn state",
    "penn state": "penn state",
    "arizona st.": "arizona state",
    "arizona state": "arizona state",
    "florida st.": "florida state",
    "florida state": "florida state",
    "michigan st.": "michigan state",
    "michigan state": "michigan state",
    "mississippi st.": "mississippi state",
    "mississippi state": "mississippi state",
    "iowa st.": "iowa state",
    "iowa state": "iowa state",
    "kansas st.": "kansas state",
    "kansas state": "kansas state",
    "washington st.": "washington state",
    "washington state": "washington state",
    "oregon st.": "oregon state",
    "oregon state": "oregon state",
    "ohio st.": "ohio state",
    "ohio state": "ohio state",
    "colorado st.": "colorado state",
    "colorado state": "colorado state",
    "utah st.": "utah state",
    "utah state": "utah state",
    "san diego st.": "san diego state",
    "san diego state": "san diego state",
    "san jose st.": "san jose state",
    "san jose state": "san jose state",
    "texas st.": "texas state",
    "texas state": "texas state",
    "illinois st.": "illinois state",
    "illinois state": "illinois state",
    "ball st.": "ball state",
    "ball state": "ball state",
    "wichita st.": "wichita state",
    "wichita state": "wichita state",
    "western ky.": "western kentucky",
    "western kentucky": "western kentucky",
    "eastern ky.": "eastern kentucky",
    "south fla.": "south florida",
    "south florida": "south florida",
    "ga. southern": "georgia southern",
    "georgia southern": "georgia southern",
    "uni": "northern iowa",
    "northern iowa": "northern iowa",
    "hawai'i": "hawaii",
    "hawaiʻi": "hawaii",
    "hawaii": "hawaii",
    "miami (fl)": "miami",
    "ole miss": "mississippi",
    "tamu": "texas a&m",
    "texas am": "texas a&m",
}


def _norm_team_key(name):
    if not name:
        return ""
    s = name.strip().lower()
    s = re.sub(r'\s*\([^)]*\)\s*$', '', s).strip()
    return TEAM_ALIASES.get(s, s)


def build_avca_rank_map(season):
    """
    Build { normalized_team_name -> rank } using the latest pre-postseason cached AVCA poll
    for the season (or final/latest available cached poll if regular-season weeks aren't cached).
    """
    preferred_order = [
        f"week-{i}" for i in range(15, 0, -1)
    ] + ["final", "preseason"]

    poll_data = None
    for wk in preferred_order:
        p = cache.get_cached_poll(season, wk)
        if p and p.get("rankings"):
            poll_data = p
            break

    rank_map = {}
    if not poll_data:
        return rank_map

    for r in poll_data.get("rankings", []):
        t = r.get("team", "")
        rk = r.get("rank")
        if t and rk is not None:
            rank_map[_norm_team_key(t)] = rk
            rank_map[t.strip().lower()] = rk
    return rank_map


def lookup_avca_rank(short_name, full_name, rank_map):
    if not rank_map:
        return None
    for candidate in (short_name, full_name):
        if not candidate:
            continue
        k = _norm_team_key(candidate)
        if k in rank_map:
            return rank_map[k]
    return None


# ── Date / Time Formatting Helpers ────────────────────────────

def _format_short_date(dt):
    return f"{dt.strftime('%b')} {dt.day}"


def _format_date_span(dates_iso):
    valid = sorted([d for d in dates_iso if d])
    if not valid:
        return "", ""
    d1 = datetime.strptime(valid[0], "%Y-%m-%d")
    d2 = datetime.strptime(valid[-1], "%Y-%m-%d")
    if d1.date() == d2.date():
        short = _format_short_date(d1)
        return f"{short}, {d1.year}", short
    if d1.month == d2.month:
        short = f"{d1.strftime('%b')} {d1.day}–{d2.day}"
        return f"{d1.strftime('%b')} {d1.day} - {d2.strftime('%b')} {d2.day}, {d2.year}", short
    short = f"{_format_short_date(d1)} – {_format_short_date(d2)}"
    return f"{_format_short_date(d1)} - {_format_short_date(d2)}, {d2.year}", short


def _convert_24h_to_12h_et(hhmm):
    if not hhmm or ":" not in str(hhmm):
        return "TBA"
    try:
        parts = str(hhmm).strip().split(":")
        h = int(parts[0])
        m = int(parts[1])
        ampm = "PM" if h >= 12 else "AM"
        h12 = h % 12 or 12
        return f"{h12}:{m:02d} {ampm} ET"
    except Exception:
        return str(hhmm)


# ── Leaf-Span Bracket Grid Layout ─────────────────────────────

def assign_bracket_grid_positions(rounds):
    """
    Assign gridRowStart / gridRowEnd (1-indexed CSS Grid row lines) to every match across
    rounds so that every feeder match aligns vertically dead-center with the slot it feeds,
    handling both standard 2^N brackets and single/double-bye conference brackets cleanly.
    Returns totalGridRows.
    """
    if not rounds:
        return 0

    match_by_id = {}
    feeders = {}  # (target_match_id, 'top'|'bottom') -> source_match
    fed_ids = set()

    for rnd in rounds:
        for m in rnd.get("matches", []):
            match_by_id[m["id"]] = m

    for m in match_by_id.values():
        nxt = m.get("nextMatchId")
        slot = (m.get("nextSlot") or "").lower()
        if nxt and nxt in match_by_id and slot in ("top", "bottom"):
            if (nxt, slot) not in feeders:
                feeders[(nxt, slot)] = m
                fed_ids.add(m["id"])

    # Roots are matches that don't feed any other match within this region (e.g. Elite 8 or Championship)
    roots = [
        m for rnd in reversed(rounds) for m in rnd.get("matches", [])
        if m["id"] not in fed_ids
    ]

    cursor = [1]  # 1-indexed CSS grid row line

    def layout_subtree(m):
        top_feeder = feeders.get((m["id"], "top"))
        bot_feeder = feeders.get((m["id"], "bottom"))

        if not top_feeder and not bot_feeder:
            start = cursor[0]
            end = start + 2
            cursor[0] = end
            m["gridRowStart"] = start
            m["gridRowEnd"] = end
            return start, end

        if top_feeder:
            t_start, _ = layout_subtree(top_feeder)
        else:
            # Bye team occupying top slot gets 2 row units for balanced spacing
            t_start = cursor[0]
            cursor[0] += 2

        if bot_feeder:
            _, b_end = layout_subtree(bot_feeder)
        else:
            cursor[0] += 2
            b_end = cursor[0]

        m["gridRowStart"] = t_start
        m["gridRowEnd"] = b_end
        return t_start, b_end

    for root in roots:
        layout_subtree(root)

    # Sort matches within each round top-to-bottom by gridRowStart
    for rnd in rounds:
        rnd["matches"].sort(key=lambda x: (x.get("gridRowStart", 9999), x.get("slot", 0)))
        for idx, m in enumerate(rnd["matches"]):
            m["slot"] = idx

    return max(1, cursor[0] - 1)


# ── 1. NCAA 64-Team Championship Scraper ──────────────────────

def _unflatten_nuxt_array(arr):
    memo = {}

    def resolve(idx):
        if not isinstance(idx, int) or idx < 0 or idx >= len(arr):
            return idx
        if idx in memo:
            return memo[idx]
        val = arr[idx]
        if isinstance(val, list):
            if (
                len(val) == 2
                and isinstance(val[0], str)
                and val[0] in ("ShallowReactive", "Reactive", "ShallowRef", "Ref", "EmptyRef", "EmptyShallowRef")
            ):
                res = resolve(val[1])
                memo[idx] = res
                return res
            res = []
            memo[idx] = res
            res.extend(resolve(x) for x in val)
            return res
        if isinstance(val, dict):
            res = {}
            memo[idx] = res
            for k, v in val.items():
                res[k] = resolve(v)
            return res
        return val

    return resolve(0)


def _find_championship_dict(obj):
    if isinstance(obj, dict):
        if "games" in obj and "rounds" in obj and "regions" in obj:
            return obj
        for v in obj.values():
            found = _find_championship_dict(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_championship_dict(v)
            if found:
                return found
    return None


def _region_for_ncaa_game(g):
    bpid = int(g.get("bracketPositionId") or 0)
    rnd = bpid // 100
    pos = bpid % 100
    if rnd >= 5:
        return 5
    counts = {1: 32, 2: 16, 3: 8, 4: 4}
    total = counts.get(rnd, 32)
    return min(4, max(1, ((pos - 1) * 4) // total + 1))


def scrape_ncaa_bracket(season, force=False, offline_only=False):
    if force and not offline_only:
        cache.invalidate_cached_tournament(season, "ncaa", include_final=False)

    cached = cache.get_cached_tournament(season, "ncaa", allow_stale=offline_only)
    if cached is not None:
        return cached

    if offline_only:
        return None

    url = NCAA_BRACKET_URL.format(season=season)
    scraper.safe_print(f"  [TOURNAMENT FETCH] {url}")
    headers = {"User-Agent": scraper.USER_AGENT}
    resp = requests.get(url, headers=headers, timeout=25)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    nuxt_tag = soup.find("script", id="__NUXT_DATA__")
    if not nuxt_tag or not nuxt_tag.string:
        raise RuntimeError(f"Could not find __NUXT_DATA__ bracket payload on {url}")

    root = _unflatten_nuxt_array(json.loads(nuxt_tag.string))
    champ = _find_championship_dict(root)
    if not champ or not champ.get("games"):
        raise RuntimeError(f"No NCAA bracket games found for season {season}")

    rank_map = build_avca_rank_map(season)

    # Region metadata from NCAA payload
    raw_regions = {
        int(r["sectionId"]): (r.get("title") or "").strip()
        for r in (champ.get("regions") or [])
        if r.get("sectionId") is not None
    }

    games_by_region_round = {sec: {} for sec in (1, 2, 3, 4, 5)}
    top_seed_by_region = {}
    flat_matches = []
    all_dates_iso = []

    raw_games = sorted(champ.get("games", []), key=lambda x: int(x.get("bracketPositionId") or 0))

    for g in raw_games:
        bpid = int(g.get("bracketPositionId") or 0)
        if bpid <= 0:
            continue
        rnd_num = bpid // 100
        round_name = NCAA_ROUND_LABELS.get(rnd_num, f"Round {rnd_num}")
        reg_num = _region_for_ncaa_game(g)

        teams = g.get("teams") or []
        top_raw = next((t for t in teams if t.get("isTop") is True), teams[0] if len(teams) >= 1 else {})
        bot_raw = next((t for t in teams if t.get("isTop") is False), teams[1] if len(teams) >= 2 else {})

        def build_team_slot(tr):
            if not tr:
                return {"name": "TBD", "seed": None, "avcaRank": None, "score": None, "isWinner": False, "isHome": False}
            short = (tr.get("nameShort") or tr.get("textOverride") or "").strip() or "TBD"
            full = (tr.get("nameFull") or "").strip()
            seed_val = tr.get("seed")
            if isinstance(seed_val, str) and seed_val.isdigit():
                seed_val = int(seed_val)
            elif not isinstance(seed_val, int):
                seed_val = None
            sc = tr.get("score")
            if isinstance(sc, str) and sc.isdigit():
                sc = int(sc)
            elif not isinstance(sc, int):
                sc = None
            avca_rk = lookup_avca_rank(short, full, rank_map) if short != "TBD" else None
            return {
                "name": short,
                "seed": seed_val,
                "avcaRank": avca_rk,
                "score": sc,
                "isWinner": bool(tr.get("isWinner")),
                "isHome": bool(tr.get("isHome")),
            }

        top_team = build_team_slot(top_raw)
        bot_team = build_team_slot(bot_raw)

        # Remember #1 regional seed to label unnamed regions nicely
        if rnd_num == 1 and reg_num in (1, 2, 3, 4):
            if top_team["seed"] == 1 and top_team["name"] != "TBD":
                top_seed_by_region[reg_num] = top_team["name"]
            elif bot_team["seed"] == 1 and bot_team["name"] != "TBD":
                top_seed_by_region[reg_num] = bot_team["name"]

        date_iso = None
        date_label = "TBA"
        raw_date = (g.get("startDate") or "").strip()
        if raw_date:
            try:
                dt = datetime.strptime(raw_date, "%m/%d/%Y")
                date_iso = dt.strftime("%Y-%m-%d")
                date_label = _format_short_date(dt)
                all_dates_iso.append(date_iso)
            except ValueError:
                date_label = raw_date

        time_label = _convert_24h_to_12h_et(g.get("startTime")) if g.get("hasStartTime") else "TBA"
        is_completed = (
            str(g.get("gameState") or "").upper() == "F"
            or str(g.get("statusCodeDisplay") or "").lower() == "final"
            or top_team["isWinner"]
            or bot_team["isWinner"]
        )
        broadcaster = ""
        if isinstance(g.get("broadcaster"), dict):
            broadcaster = (g["broadcaster"].get("name") or "").strip()

        game_url = f"https://www.ncaa.com{g['url']}" if g.get("url") else ""
        victor_bpid = g.get("victorBracketPositionId")
        next_match_id = f"M-{victor_bpid}" if victor_bpid else None
        next_slot = (g.get("victorGamePosition") or "").strip().lower() or None

        match_node = {
            "id": f"M-{bpid}",
            "bracketPositionId": bpid,
            "roundNumber": rnd_num,
            "roundName": round_name,
            "slot": (bpid % 100) - 1,
            "nextMatchId": next_match_id,
            "nextSlot": next_slot,
            "date": date_label,
            "dateIso": date_iso,
            "time": time_label,
            "broadcaster": broadcaster,
            "isCompleted": is_completed,
            "statusText": (g.get("finalMessage") or ("FINAL" if is_completed else time_label)).strip(),
            "gameUrl": game_url,
            "topTeam": top_team,
            "bottomTeam": bot_team,
        }
        games_by_region_round[reg_num].setdefault(rnd_num, []).append(match_node)

    # Finalize region names & build region objects
    region_names = {}
    for sec in (1, 2, 3, 4):
        explicit = raw_regions.get(sec, "")
        if explicit:
            region_names[sec] = explicit if "region" in explicit.lower() else f"{explicit} Region"
        elif sec in top_seed_by_region:
            region_names[sec] = f"{top_seed_by_region[sec]} Region"
        else:
            region_names[sec] = f"Region {sec}"
    region_names[5] = "Final Four"

    regions_out = []
    for sec in (1, 2, 3, 4, 5):
        reg_id = f"region-{sec}" if sec <= 4 else "final-four"
        rnd_nums = sorted(games_by_region_round[sec].keys())
        rounds_list = []
        for rn in rnd_nums:
            ms = games_by_region_round[sec][rn]
            rounds_list.append({
                "roundNumber": rn,
                "name": NCAA_ROUND_LABELS.get(rn, f"Round {rn}"),
                "matches": ms,
            })
            for m in ms:
                flat_matches.append(_match_node_to_slate_item(m, reg_id, region_names[sec], is_neutral=(rn >= 5)))

        total_rows = assign_bracket_grid_positions(rounds_list)

        # Determine regional champion (winner of round 4 for regions 1-4, round 6 for final-four)
        reg_champ = None
        if rounds_list and rounds_list[-1]["matches"]:
            last_m = rounds_list[-1]["matches"][0]
            if last_m["topTeam"]["isWinner"]:
                reg_champ = last_m["topTeam"]["name"]
            elif last_m["bottomTeam"]["isWinner"]:
                reg_champ = last_m["bottomTeam"]["name"]

        regions_out.append({
            "id": reg_id,
            "name": region_names[sec],
            "topSeedTeam": top_seed_by_region.get(sec),
            "regionalChampion": reg_champ,
            "totalGridRows": total_rows,
            "rounds": rounds_list,
        })

    # Overall national champion
    champion = None
    ff_reg = next((r for r in regions_out if r["id"] == "final-four"), None)
    if ff_reg and ff_reg.get("regionalChampion"):
        champion = ff_reg["regionalChampion"]

    date_range_full, date_range_short = _format_date_span(all_dates_iso)
    is_final = bool(champion) and all(m["isCompleted"] for m in flat_matches if m["awayTeam"] != "TBD" and m["homeTeam"] != "TBD")

    result = {
        "season": str(season),
        "slug": "ncaa",
        "type": "ncaa",
        "title": champ.get("title") or f"{season} NCAA DI Women's Volleyball Championship",
        "subtitle": "64-Team Single-Elimination National Championship Bracket",
        "dateRange": date_range_full,
        "shortDateRange": date_range_short,
        "isFinal": is_final,
        "noTournament": False,
        "champion": champion,
        "defaultRegionId": "final-four" if champion else "region-1",
        "regions": regions_out,
        "matches": flat_matches,
    }

    cache.save_cached_tournament(season, "ncaa", result)
    return result


def _match_node_to_slate_item(m, region_id, region_name, is_neutral=True):
    """Convert a bracket match node into a flat Slate-compatible dict for the chronological Match Slate view."""
    top = m["topTeam"]
    bot = m["bottomTeam"]
    # If one team is explicitly marked home and not neutral, put homeTeam in home slot
    if not is_neutral and top.get("isHome") and not bot.get("isHome"):
        home, away = top, bot
    elif not is_neutral and bot.get("isHome") and not top.get("isHome"):
        home, away = bot, top
    else:
        away, home = top, bot

    winner_side = "home" if home.get("isWinner") else ("away" if away.get("isWinner") else None)
    ranks = [r for r in (home.get("avcaRank"), away.get("avcaRank")) if r is not None]
    seeds = [s for s in (home.get("seed"), away.get("seed")) if s is not None]
    primary_rank = min(ranks) if ranks else (min(seeds) + 100 if seeds else 999)

    score_str = ""
    if m["isCompleted"] and home.get("score") is not None and away.get("score") is not None:
        w_sc = max(home["score"], away["score"])
        l_sc = min(home["score"], away["score"])
        score_str = f"{w_sc}-{l_sc}"

    return {
        "id": m["id"],
        "roundNumber": m["roundNumber"],
        "roundName": m["roundName"],
        "regionId": region_id,
        "regionName": region_name,
        "date": m["date"],
        "dateIso": m["dateIso"],
        "time": m["time"],
        "broadcaster": m.get("broadcaster") or "",
        "isNeutral": is_neutral,
        "homeTeam": home["name"],
        "awayTeam": away["name"],
        "homeSeed": home.get("seed"),
        "awaySeed": away.get("seed"),
        "homeRank": home.get("avcaRank"),
        "awayRank": away.get("avcaRank"),
        "homeScore": home.get("score"),
        "awayScore": away.get("score"),
        "isCompleted": m["isCompleted"],
        "winner": winner_side,
        "score": score_str,
        "result": "FINAL" if m["isCompleted"] else "",
        "primaryRank": primary_rank,
        "boxScoreUrl": m.get("gameUrl") or "",
        "recapUrl": "",
    }


# ── 2. Conference Tournament Scraper & Graph Builder ──────────

def _team_belongs_to_conf(short_name, conf_set, conf_seo, s_year):
    """Account for major 2025/2026 conference realignments when NCAA DB tags teams with current conferences."""
    if s_year <= 2025:
        if short_name in ("Hawaii", "UC Davis"):
            return conf_seo == "big-west"
        if short_name == "UTEP":
            return conf_seo == "cusa"
        if short_name in ("Utah St.", "Boise St.", "Colorado St.", "Fresno St.", "San Diego St."):
            return conf_seo == "mountain-west"
    if s_year <= 2024 and short_name == "Grand Canyon":
        return conf_seo == "wac"
    return conf_seo in conf_set


def _selection_sunday_for_year(year):
    """Selection Sunday is the Sunday immediately following US Thanksgiving (4th Thursday of November)."""
    nov1 = date(int(year), 11, 1)
    offset_to_thu = (3 - nov1.weekday()) % 7
    fourth_thu = nov1 + timedelta(days=offset_to_thu + 21)
    return fourth_thu + timedelta(days=3)


def _fetch_november_window_scoreboards(year, force=False):
    """Fetch & memoize D1 women's volleyball scoreboards for the 16-day conference tournament window."""
    sel_sun = _selection_sunday_for_year(year)
    start_d = sel_sun - timedelta(days=15)
    by_day = {}
    d = start_d
    headers = {"User-Agent": scraper.USER_AGENT}

    while d <= sel_sun:
        d_iso = d.isoformat()
        if not force and d_iso in _daily_scoreboard_mem:
            by_day[d_iso] = _daily_scoreboard_mem[d_iso]
        else:
            url = NCAA_SCOREBOARD_API.format(year=d.year, month=d.month, day=d.day)
            try:
                r = requests.get(url, headers=headers, timeout=15)
                if r.status_code == 200:
                    games = r.json().get("games", [])
                    _daily_scoreboard_mem[d_iso] = games
                    by_day[d_iso] = games
                else:
                    by_day[d_iso] = []
            except Exception as e:
                scraper.safe_print(f"  [CONF SCOREBOARD WARN] {d_iso}: {e}")
                by_day[d_iso] = []
        d += timedelta(days=1)

    return by_day


def _conference_round_label(round_idx, total_rounds):
    from_end = total_rounds - round_idx  # 0 = Championship, 1 = Semifinals, 2 = Quarterfinals...
    if from_end == 0:
        return "Championship"
    if from_end == 1:
        return "Semifinals"
    if from_end == 2:
        return "Quarterfinals"
    if round_idx == 1:
        return "First Round"
    return f"Round {round_idx}"


def _build_tree_from_root(final, prior_completed, intra_matches_on_day):
    """Build a single-elimination bracket tree backwards from a candidate championship match."""
    tree_list = [final]
    depth = {final["id"]: 0}
    next_edge = {}

    waiting_slot = {
        final["away"]: (final["id"], "top", final["dateIso"]),
        final["home"]: (final["id"], "bottom", final["dateIso"]),
    }
    eliminated_after = set()

    earlier_days = sorted({m["dateIso"] for m in prior_completed if m["dateIso"] <= final["dateIso"]}, reverse=True)

    for d_iso in earlier_days:
        day_games = [m for m in prior_completed if m["dateIso"] == d_iso and m["id"] != final["id"]]
        if d_iso == final["dateIso"]:
            day_games = [m for m in day_games if (m["epoch"], m["id"]) < (final["epoch"], final["id"])]
        if not day_games:
            continue

        candidates = []
        temp_waiting = dict(waiting_slot)
        temp_elim = set(eliminated_after)

        for m in reversed(day_games):
            w, l = m["winner"], m["loser"]
            if w not in temp_waiting:
                continue
            if l in temp_waiting or l in temp_elim:
                continue
            parent_id, slot, parent_date = temp_waiting[w]
            gap_days = (date.fromisoformat(parent_date) - date.fromisoformat(d_iso)).days
            if gap_days < 0 or gap_days > 3:
                continue
            candidates.append((m, parent_id, slot, gap_days))
            del temp_waiting[w]
            temp_elim.add(l)
            temp_waiting[m["away"]] = (m["id"], "top", d_iso)
            temp_waiting[m["home"]] = (m["id"], "bottom", d_iso)

        if not candidates:
            continue

        max_gap = max(c[3] for c in candidates)
        if max_gap >= 3 and len(candidates) < len(intra_matches_on_day.get(d_iso, [])):
            continue

        for m, parent_id, slot, _ in candidates:
            tree_list.append(m)
            depth[m["id"]] = depth[parent_id] + 1
            next_edge[m["id"]] = (parent_id, slot)

        waiting_slot = temp_waiting
        eliminated_after = temp_elim

    tree_list.reverse()
    return tree_list, depth, next_edge


def _extract_single_elim_conference_tree(conf_matches, sel_sun):
    """
    Given chronological candidate conference matches in the November postseason window
    (including matches where at least one team carries conf_seo so historical realignments
    like Hawaii in Big West or UTEP in CUSA remain connected), extract the best valid
    single-elimination tournament tree whose majority of teams belong to conf_seo.
    """
    if not conf_matches:
        return [], {}, {}, False

    today = datetime.utcnow().date()
    completed = [m for m in conf_matches if m["winner"] and m["loser"]]
    upcoming = [m for m in conf_matches if not (m["winner"] and m["loser"]) and (m.get("awayHasConf") and m.get("homeHasConf"))]

    intra_matches_on_day = {}
    for m in conf_matches:
        if m.get("awayHasConf") and m.get("homeHasConf"):
            intra_matches_on_day.setdefault(m["dateIso"], []).append(m)

    # Case A: Completed tournament
    if completed and (today > sel_sun or not upcoming):
        best_result = None
        best_score_key = (-1, "")

        # Evaluate candidate championship matches from latest backwards
        for idx in range(len(completed) - 1, -1, -1):
            cand_final = completed[idx]
            if not (cand_final.get("awayHasConf") or cand_final.get("homeHasConf")):
                continue
            tree_list, depth, next_edge = _build_tree_from_root(cand_final, completed[:idx + 1], intra_matches_on_day)

            # Collect distinct teams & check that majority belong to conf_seo
            team_conf_flags = {}
            for tm in tree_list:
                team_conf_flags[tm["away"]] = team_conf_flags.get(tm["away"], False) or bool(tm.get("awayHasConf"))
                team_conf_flags[tm["home"]] = team_conf_flags.get(tm["home"], False) or bool(tm.get("homeHasConf"))

            conf_team_count = sum(1 for v in team_conf_flags.values() if v)
            if conf_team_count * 2 <= len(team_conf_flags):
                continue

            score_key = (len(tree_list), cand_final["dateIso"])
            if score_key > best_score_key:
                best_score_key = score_key
                is_fin = today >= date.fromisoformat(cand_final["dateIso"]) and not upcoming
                best_result = (tree_list, depth, next_edge, is_fin)

        if best_result:
            return best_result

    # Case B: Live / in-progress tournament with upcoming scheduled matches
    intra_only = [m for m in conf_matches if m.get("awayHasConf") and m.get("homeHasConf")]
    if not intra_only:
        return [], {}, {}, False
    all_dates = sorted({m["dateIso"] for m in intra_only})
    cluster_dates = {all_dates[-1]}
    cur = date.fromisoformat(all_dates[-1])
    for d_str in reversed(all_dates[:-1]):
        prev_d = date.fromisoformat(d_str)
        if (cur - prev_d).days <= 2:
            cluster_dates.add(d_str)
            cur = prev_d
        else:
            break

    active_matches = [m for m in intra_only if m["dateIso"] in cluster_dates]
    sorted_cluster_dates = sorted(cluster_dates)
    total_r = len(sorted_cluster_dates)
    depth = {
        m["id"]: (total_r - 1 - sorted_cluster_dates.index(m["dateIso"]))
        for m in active_matches
    }
    return active_matches, depth, {}, False


def scrape_conference_tournament(season, slug, force=False, offline_only=False):
    conf = CONF_BY_SLUG.get(slug)
    if not conf:
        raise ValueError(f"Unknown conference slug: {slug}")

    if force and not offline_only:
        cache.invalidate_cached_tournament(season, slug, include_final=False)

    cached = cache.get_cached_tournament(season, slug, allow_stale=offline_only)
    if cached is not None:
        return cached

    s_year = int(str(season).split('-')[0])
    min_yr = conf.get("minTournamentYear")
    has_tourn = (min_yr is not None) and (s_year >= min_yr)

    if not has_tourn:
        info_bundle = {
            "season": str(season),
            "slug": slug,
            "type": "conference",
            "category": conf["category"],
            "name": conf["name"],
            "title": f"{season} {conf['name']} Women's Volleyball",
            "subtitle": "Automatic Qualifier Determined by Regular-Season Standings",
            "dateRange": "Regular Season",
            "shortDateRange": "Reg. Season AQ",
            "isFinal": True,
            "noTournament": True,
            "noTournamentNote": conf.get("noTournamentNote") or "This conference awards its NCAA automatic bid via regular-season standings without a postseason tournament.",
            "champion": None,
            "defaultRegionId": "main",
            "regions": [],
            "matches": [],
        }
        cache.save_cached_tournament(season, slug, info_bundle)
        return info_bundle

    if offline_only:
        return None

    rank_map = build_avca_rank_map(season)
    sel_sun = _selection_sunday_for_year(s_year)
    by_day = _fetch_november_window_scoreboards(s_year, force=force)
    conf_seo = conf["conferenceSeo"]

    raw_matches = []
    for d_iso in sorted(by_day.keys()):
        for item in by_day[d_iso]:
            g = item.get("game") or {}
            away = g.get("away") or {}
            home = g.get("home") or {}
            a_short = (away.get("names", {}).get("short") or "").strip() or "TBD"
            h_short = (home.get("names", {}).get("short") or "").strip() or "TBD"
            c1 = {c.get("conferenceSeo") for c in (away.get("conferences") or [])}
            c2 = {c.get("conferenceSeo") for c in (home.get("conferences") or [])}
            away_has_conf = _team_belongs_to_conf(a_short, c1, conf_seo, s_year)
            home_has_conf = _team_belongs_to_conf(h_short, c2, conf_seo, s_year)
            if not (away_has_conf or home_has_conf):
                continue

            a_full = (away.get("names", {}).get("full") or "").strip()
            h_full = (home.get("names", {}).get("full") or "").strip()

            def parse_int_or_none(v):
                if isinstance(v, int):
                    return v
                if isinstance(v, str) and v.strip().isdigit():
                    return int(v.strip())
                return None

            a_score = parse_int_or_none(away.get("score"))
            h_score = parse_int_or_none(home.get("score"))
            a_seed = parse_int_or_none(away.get("seed"))
            h_seed = parse_int_or_none(home.get("seed"))
            a_win = bool(away.get("winner"))
            h_win = bool(home.get("winner"))

            try:
                epoch = int(g.get("startTimeEpoch") or 0)
            except ValueError:
                epoch = 0

            dt_obj = datetime.strptime(d_iso, "%Y-%m-%d")
            raw_time = (g.get("startTime") or "").strip() or "TBA"
            game_state = (g.get("gameState") or "").lower()
            is_comp = game_state == "final" or a_win or h_win

            raw_matches.append({
                "id": f"G-{g.get('gameID')}",
                "dateIso": d_iso,
                "date": _format_short_date(dt_obj),
                "time": raw_time,
                "epoch": epoch,
                "broadcaster": (g.get("network") or "").strip(),
                "gameUrl": f"https://www.ncaa.com{g['url']}" if g.get("url") else "",
                "isCompleted": is_comp,
                "statusText": (g.get("finalMessage") or ("FINAL" if is_comp else raw_time)).strip(),
                "away": a_short,
                "awayFull": a_full,
                "awayHasConf": away_has_conf,
                "awaySeed": a_seed,
                "awayScore": a_score,
                "awayWinner": a_win,
                "home": h_short,
                "homeFull": h_full,
                "homeHasConf": home_has_conf,
                "homeSeed": h_seed,
                "homeScore": h_score,
                "homeWinner": h_win,
                "winner": a_short if a_win else (h_short if h_win else None),
                "loser": h_short if a_win else (a_short if h_win else None),
            })

    raw_matches.sort(key=lambda m: (m["dateIso"], m["epoch"], m["id"]))

    if not raw_matches:
        empty_bundle = {
            "season": str(season),
            "slug": slug,
            "type": "conference",
            "category": conf["category"],
            "name": conf["name"],
            "title": f"{season} {conf['fullTitle']}",
            "subtitle": f"{conf['category']} Single-Elimination Conference Championship",
            "dateRange": "Schedule TBA",
            "shortDateRange": "TBA",
            "isFinal": False,
            "noTournament": False,
            "champion": None,
            "defaultRegionId": "main",
            "regions": [],
            "matches": [],
        }
        return empty_bundle

    tree_matches, depth_map, next_edge, is_final = _extract_single_elim_conference_tree(raw_matches, sel_sun)
    max_depth = max(depth_map.values()) if depth_map else 0
    total_rounds = max_depth + 1

    rounds_by_num = {r: [] for r in range(1, total_rounds + 1)}
    all_dates_iso = []

    for idx, m in enumerate(tree_matches):
        rnd_num = total_rounds - depth_map.get(m["id"], 0)
        rnd_name = _conference_round_label(rnd_num, total_rounds)
        nxt_id, nxt_slot = next_edge.get(m["id"], (None, None))
        all_dates_iso.append(m["dateIso"])

        top_team = {
            "name": m["away"],
            "seed": m["awaySeed"],
            "avcaRank": lookup_avca_rank(m["away"], m["awayFull"], rank_map),
            "score": m["awayScore"],
            "isWinner": m["awayWinner"],
            "isHome": False,
        }
        bot_team = {
            "name": m["home"],
            "seed": m["homeSeed"],
            "avcaRank": lookup_avca_rank(m["home"], m["homeFull"], rank_map),
            "score": m["homeScore"],
            "isWinner": m["homeWinner"],
            "isHome": True,
        }

        node = {
            "id": m["id"],
            "roundNumber": rnd_num,
            "roundName": rnd_name,
            "slot": idx,
            "nextMatchId": nxt_id,
            "nextSlot": nxt_slot,
            "date": m["date"],
            "dateIso": m["dateIso"],
            "time": m["time"],
            "broadcaster": m["broadcaster"],
            "isCompleted": m["isCompleted"],
            "statusText": m["statusText"],
            "gameUrl": m["gameUrl"],
            "topTeam": top_team,
            "bottomTeam": bot_team,
        }
        rounds_by_num[rnd_num].append(node)

    rounds_list = [
        {
            "roundNumber": rn,
            "name": _conference_round_label(rn, total_rounds),
            "matches": rounds_by_num[rn],
        }
        for rn in range(1, total_rounds + 1)
        if rounds_by_num[rn]
    ]

    total_rows = assign_bracket_grid_positions(rounds_list)

    flat_matches = []
    for rnd in rounds_list:
        for m in rnd["matches"]:
            flat_matches.append(_match_node_to_slate_item(m, "main", conf["name"], is_neutral=True))

    champion = None
    if is_final and rounds_list and rounds_list[-1]["matches"]:
        fin = rounds_list[-1]["matches"][0]
        if fin["topTeam"]["isWinner"]:
            champion = fin["topTeam"]["name"]
        elif fin["bottomTeam"]["isWinner"]:
            champion = fin["bottomTeam"]["name"]

    date_range_full, date_range_short = _format_date_span(all_dates_iso)
    team_count = len(flat_matches) + 1 if is_final else None
    sub_prefix = f"{team_count}-Team " if team_count else ""

    result = {
        "season": str(season),
        "slug": slug,
        "type": "conference",
        "category": conf["category"],
        "name": conf["name"],
        "title": f"{season} {conf['fullTitle']}",
        "subtitle": f"{sub_prefix}Single-Elimination Bracket · Automatic NCAA Qualifier",
        "dateRange": date_range_full,
        "shortDateRange": date_range_short,
        "isFinal": is_final,
        "noTournament": False,
        "champion": champion,
        "defaultRegionId": "main",
        "regions": [
            {
                "id": "main",
                "name": f"{conf['name']} Bracket",
                "topSeedTeam": None,
                "regionalChampion": champion,
                "totalGridRows": total_rows,
                "rounds": rounds_list,
            }
        ],
        "matches": flat_matches,
    }

    cache.save_cached_tournament(season, slug, result)
    return result


def scrape_tournament(season, slug, force=False, offline_only=False):
    if slug == "ncaa":
        return scrape_ncaa_bracket(season, force=force, offline_only=offline_only)
    return scrape_conference_tournament(season, slug, force=force, offline_only=offline_only)
