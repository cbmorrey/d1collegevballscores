/* ============================================================
   D1 Volleyball Scores Dashboard — app.js
   Static shell version (mock API data).
   Dynamic scraping will be layered in next.
   ============================================================ */

'use strict';

// ── State ──────────────────────────────────────────────────
const state = {
  mode: 'local',            // 'local' (Flask server) | 'static' (Cloudflare Pages + GitHub Actions)
  manifest: null,
  currentBundleGeneratedAt: null,
  scrapePollTimer: null,
  scrapeElapsedTimer: null,
  pendingScrapeTarget: null,
  season: '2026',
  phase: 'regular',         // 'regular' | 'conference' | 'ncaa'
  conferenceSlug: 'big-ten',
  tournamentsList: [],
  currentTournament: null,
  activeRegionId: null,
  tournamentView: 'bracket', // 'bracket' | 'slate'
  tournamentRoundFilter: 'all',
  week: 'preseason',
  rankings: [],
  activeTeam: null,
  loadingScores: new Set(),
  teamScores: {},           // cache: teamName -> games[]
  weekStartDate: null,
  weekEndDate: null,
  slate: [],
  slateNextWeek: null,
  slateNextWeekLabel: null,
  slateStartDate: null,
  slateEndDate: null,
  slateDateRange: null,
  activeView: 'results'     // 'results' | 'slate' | 'both'
};

const PASSCODE_STORAGE_KEY = 'vb_scrape_passcode';

// ── DOM References ──────────────────────────────────────────
const seasonSelect        = document.getElementById('season-select');
const weekSelect          = document.getElementById('week-select');
const confSelect          = document.getElementById('conf-select');
const weekControlGroup    = document.getElementById('week-control-group');
const confControlGroup    = document.getElementById('conf-control-group');
const phaseBtnRegular     = document.getElementById('phase-btn-regular');
const phaseBtnConference  = document.getElementById('phase-btn-conference');
const phaseBtnNcaa        = document.getElementById('phase-btn-ncaa');
const loadBtn             = document.getElementById('load-btn');
const loadBtnLabel        = document.getElementById('load-btn-label');
const regularSeasonGrid   = document.getElementById('regular-season-grid');

// Postseason Tournament DOM References
const tournamentWorkspace     = document.getElementById('tournament-workspace');
const tournamentHero          = document.getElementById('tournament-hero');
const tournamentCatPill       = document.getElementById('tournament-cat-pill');
const tournamentDatesPill     = document.getElementById('tournament-dates-pill');
const tournamentTitleEl       = document.getElementById('tournament-title');
const tournamentSubtitleEl    = document.getElementById('tournament-subtitle');
const tournamentChampCard     = document.getElementById('tournament-champ-card');
const tournamentChampLabel    = document.getElementById('tournament-champ-label');
const tournamentChampTeam     = document.getElementById('tournament-champ-team');
const tournamentRefreshBtn    = document.getElementById('tournament-refresh-btn');
const tournamentSubbar        = document.getElementById('tournament-subbar');
const tournamentRegionTabs    = document.getElementById('tournament-region-tabs');
const tournTabBracket         = document.getElementById('tourn-tab-bracket');
const tournTabSlate           = document.getElementById('tourn-tab-slate');
const tournSlateBadge         = document.getElementById('tourn-slate-badge');
const tournamentBracketSection = document.getElementById('tournament-bracket-section');
const tournamentBracketPanel  = document.getElementById('tournament-bracket-panel');
const tournamentSlateSection  = document.getElementById('tournament-slate-section');
const tournamentRoundFilters  = document.getElementById('tournament-round-filters');
const tournamentSlateList     = document.getElementById('tournament-slate-list');
const rankingsList        = document.getElementById('rankings-list');
const rankingsCount       = document.getElementById('rankings-count');
const rankingsPanelSub    = document.getElementById('rankings-panel-subtitle');
const scoresPanel         = document.getElementById('scores-panel');
const scoresLoadedCount   = document.getElementById('scores-loaded-count');
const pollInfoBar         = document.getElementById('poll-info-bar');
const pollDateLabel       = document.getElementById('poll-date-label');
const pollDaterangeLabel  = document.getElementById('poll-daterange-label');
const refreshScrapeBtn    = document.getElementById('refresh-scrape-btn');
const toastContainer      = document.getElementById('toast-container');
const toggleAllBtn        = document.getElementById('toggle-all-btn');

// Cloud Scrape Modal & Progress Banner DOM References
const scrapeModal          = document.getElementById('scrape-modal');
const scrapeModalDesc      = document.getElementById('scrape-modal-desc');
const scrapeModalForm      = document.getElementById('scrape-modal-form');
const scrapePasscodeInput  = document.getElementById('scrape-passcode-input');
const scrapeRememberCb     = document.getElementById('scrape-remember-cb');
const scrapeModalError     = document.getElementById('scrape-modal-error');
const scrapeCancelBtn      = document.getElementById('scrape-cancel-btn');
const scrapeSubmitBtn      = document.getElementById('scrape-submit-btn');
const scrapeProgressBanner = document.getElementById('scrape-progress-banner');
const scrapeProgressText   = document.getElementById('scrape-progress-text');
const scrapeProgressElapsed = document.getElementById('scrape-progress-elapsed');

// Slate & View Switcher DOM References
const tabResults          = document.getElementById('tab-results');
const tabSlate            = document.getElementById('tab-slate');
const tabBoth             = document.getElementById('tab-both');
const tabResultsLabel     = document.getElementById('tab-results-label');
const tabSlateLabel       = document.getElementById('tab-slate-label');
const slateBadge          = document.getElementById('slate-badge');
const resultsSection      = document.getElementById('results-section');
const slateSection        = document.getElementById('slate-section');
const slateSectionTitle   = document.getElementById('slate-section-title');
const slateLoadedCount    = document.getElementById('slate-loaded-count');
const slateDaterangeBadge = document.getElementById('slate-daterange-badge');
const slatePanel          = document.getElementById('slate-panel');
const slateEmptyState     = document.getElementById('slate-empty-state');
const slateMatchesList    = document.getElementById('slate-matches-list');

// ── Event Listeners ─────────────────────────────────────────
loadBtn.addEventListener('click', handleLoadClick);
seasonSelect.addEventListener('change', async () => {
  state.season = seasonSelect.value;
  await Promise.all([
    refreshWeekOptions(state.season),
    refreshTournamentOptions(state.season)
  ]);
  if (state.phase !== 'regular') {
    handleLoadClick();
  }
});
weekSelect.addEventListener('change', () => { state.week = weekSelect.value; });
if (confSelect) {
  confSelect.addEventListener('change', () => {
    state.conferenceSlug = confSelect.value;
    if (state.phase === 'conference') {
      handleLoadClick();
    }
  });
}
if (phaseBtnRegular)    phaseBtnRegular.addEventListener('click', () => switchPhase('regular'));
if (phaseBtnConference) phaseBtnConference.addEventListener('click', () => switchPhase('conference'));
if (phaseBtnNcaa)       phaseBtnNcaa.addEventListener('click', () => switchPhase('ncaa'));
if (tournTabBracket)    tournTabBracket.addEventListener('click', () => switchTournamentView('bracket'));
if (tournTabSlate)      tournTabSlate.addEventListener('click', () => switchTournamentView('slate'));
if (tournamentRefreshBtn) {
  tournamentRefreshBtn.addEventListener('click', () => {
    const slug = state.phase === 'ncaa' ? 'ncaa' : state.conferenceSlug;
    openScrapeModal({
      season: state.season,
      week: `tourn:${slug}`,
      force: true,
      isMissing: false
    });
  });
}
if (toggleAllBtn) {
  toggleAllBtn.addEventListener('click', handleToggleAllClick);
}
if (tabResults) tabResults.addEventListener('click', () => switchView('results'));
if (tabSlate)   tabSlate.addEventListener('click', () => switchView('slate'));
if (tabBoth)    tabBoth.addEventListener('click', () => switchView('both'));
if (refreshScrapeBtn) {
  refreshScrapeBtn.addEventListener('click', () => {
    openScrapeModal({
      season: state.season,
      week: state.week,
      force: true,
      isMissing: false
    });
  });
}
if (scrapeCancelBtn) scrapeCancelBtn.addEventListener('click', closeScrapeModal);
if (scrapeModal) {
  scrapeModal.addEventListener('click', (e) => {
    if (e.target === scrapeModal) closeScrapeModal();
  });
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && scrapeModal && scrapeModal.style.display !== 'none') {
    closeScrapeModal();
  }
});
if (scrapeModalForm) {
  scrapeModalForm.addEventListener('submit', handleScrapeFormSubmit);
}

// ── Main Load Handler ────────────────────────────────────────
async function handleLoadClick() {
  state.season = seasonSelect.value;

  if (state.phase !== 'regular') {
    const slug = state.phase === 'ncaa' ? 'ncaa' : (confSelect?.value || state.conferenceSlug || 'big-ten');
    state.conferenceSlug = state.phase === 'conference' ? slug : state.conferenceSlug;
    setLoadingState(true);
    try {
      await loadTournamentData(state.season, slug);
    } catch (err) {
      console.error('Tournament load error:', err);
      showToast('Failed to load tournament bracket.', 'error');
    } finally {
      setLoadingState(false);
    }
    return;
  }

  state.week = weekSelect.value;

  setLoadingState(true);
  clearScoresPanel();
  clearSlatePanel();

  try {
    if (state.mode === 'static') {
      await loadStaticWeekBundle(state.season, state.week);
    } else {
      await loadRankings();
      await Promise.all([
        loadAllTeamScores(),
        loadUpcomingSlate()
      ]);
    }
  } catch (err) {
    console.error('Load error:', err);
    showToast('Failed to load data. Is the server running?', 'error');
  } finally {
    setLoadingState(false);
  }
}

// ── Apply Poll Metadata & Render Rankings ────────────────────
function applyPollData(data) {
  state.rankings           = data.rankings || [];
  state.weekStartDate      = data.weekStartDate || null;
  state.weekEndDate        = data.weekEndDate   || null;
  state.slateNextWeek      = data.nextWeek || null;
  state.slateNextWeekLabel = data.nextWeekLabel || null;
  state.slateStartDate     = data.nextWeekStartDate || null;
  state.slateEndDate       = data.nextWeekEndDate || null;
  state.slateDateRange     = data.nextWeekDateRange || '';

  // Update tab labels
  if (tabResultsLabel) tabResultsLabel.textContent = `Match Results (${formatWeekLabel(state.week)})`;
  if (tabSlateLabel)   tabSlateLabel.textContent   = `Upcoming Slate (${state.slateNextWeekLabel || 'Next Week'})`;

  // Update poll info bar
  pollDateLabel.textContent      = data.pollDate      || '—';
  pollDaterangeLabel.textContent = data.weekDateRange || 'N/A (Preseason)';
  pollInfoBar.style.display = 'flex';
  if (refreshScrapeBtn) {
    refreshScrapeBtn.style.display = state.mode === 'static' ? 'inline-flex' : 'none';
  }

  renderRankings(state.rankings);
  rankingsCount.textContent    = `${state.rankings.length} teams`;
  rankingsPanelSub.textContent = `${state.season} · ${formatWeekLabel(state.week)}`;
}

// ── Load Rankings from API (Local Server Mode) ───────────────
async function loadRankings() {
  const url = `/api/poll?season=${state.season}&week=${encodeURIComponent(state.week)}`;
  const res  = await fetch(url);

  if (!res.ok) throw new Error(`Poll API error: ${res.status}`);

  const data = await res.json();
  if (data.error) throw new Error(data.error);

  applyPollData(data);

  // Refresh week pulldown labels so newly cached weeks display their poll date
  refreshWeekOptions(state.season);
}

// ── Render Rankings List ─────────────────────────────────────
function renderRankings(rankings) {
  rankingsList.innerHTML = '';

  if (!rankings.length) {
    rankingsList.innerHTML = '<li style="padding:2rem;text-align:center;color:var(--c-text-muted)">No rankings found for this week.</li>';
    return;
  }

  rankings.forEach((r) => {
    const li = document.createElement('li');
    li.className = 'ranking-row';
    li.setAttribute('role', 'listitem');
    li.setAttribute('tabindex', '0');
    li.setAttribute('aria-label', `#${r.rank} ${r.team}, record ${r.record}`);
    li.dataset.team = r.team;

    const badgeClass = r.rank <= 3 ? 'top-3' : r.rank <= 10 ? 'rank-4-10' : 'other';

    const diff = r.prev !== null && r.prev !== undefined ? r.prev - r.rank : 0;
    const trendClass  = diff > 0 ? 'up' : diff < 0 ? 'down' : 'same';
    const trendSymbol = diff > 0 ? `▲${diff}` : diff < 0 ? `▼${Math.abs(diff)}` : '–';

    li.innerHTML = `
      <div class="rank-badge ${badgeClass}" aria-hidden="true">${r.rank}</div>
      <span class="row-team-name">${escHtml(r.team)}</span>
      <span class="row-record" aria-label="Record ${r.record}">${escHtml(r.record)}</span>
      <span class="row-trend ${trendClass}" aria-label="Trend ${trendSymbol}">${trendSymbol}</span>
    `;

    li.addEventListener('click', () => scrollToTeamCard(r.team));
    li.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') scrollToTeamCard(r.team);
    });

    rankingsList.appendChild(li);
  });
}

// ── Load Scores for All Teams ────────────────────────────────
async function loadAllTeamScores() {
  if (!state.rankings.length) return;

  // Render skeleton cards immediately
  renderSkeletonCards(state.rankings);
  scoresLoadedCount.textContent = `Loading ${state.rankings.length} teams…`;

  // Load scores in parallel (batches of 5 to avoid overloading)
  const batchSize = 5;
  let loaded = 0;

  for (let i = 0; i < state.rankings.length; i += batchSize) {
    const batch = state.rankings.slice(i, i + batchSize);
    await Promise.all(batch.map(async (r) => {
      try {
        const data = await fetchTeamScores(r.team);
        state.teamScores[r.team] = data;
        replaceSkeletonWithCard(r, data);
      } catch {
        replaceSkeletonWithCard(r, { error: true, games: [] });
      }
      loaded++;
      scoresLoadedCount.textContent = `${loaded} / ${state.rankings.length} loaded`;
    }));
  }

  scoresLoadedCount.textContent = `${state.rankings.length} teams loaded`;
  updateToggleAllBtn();
}

// ── Fetch Scores for One Team ────────────────────────────────
async function fetchTeamScores(team) {
  let url = `/api/scores?team=${encodeURIComponent(team)}&season=${state.season}`;
  if (state.weekStartDate) url += `&startDate=${state.weekStartDate}`;
  if (state.weekEndDate)   url += `&endDate=${state.weekEndDate}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Scores API error: ${res.status}`);
  return res.json();
}

// ── Render Skeleton Cards ────────────────────────────────────
function renderSkeletonCards(rankings) {
  scoresPanel.innerHTML = '';
  rankings.forEach((r) => {
    const div = document.createElement('div');
    div.className = 'skeleton-card';
    div.id = `skeleton-${slugify(r.team)}`;
    div.innerHTML = `
      <div class="skeleton-line w-40"></div>
      <div class="skeleton-line w-80"></div>
      <div class="skeleton-line w-60"></div>
    `;
    scoresPanel.appendChild(div);
  });
}

// ── Replace Skeleton with Real Card ─────────────────────────
function replaceSkeletonWithCard(ranking, data) {
  const skeletonId = `skeleton-${slugify(ranking.team)}`;
  const skeleton   = document.getElementById(skeletonId);

  const card = buildTeamCard(ranking, data);

  if (skeleton) {
    skeleton.replaceWith(card);
  } else {
    scoresPanel.appendChild(card);
  }
}

// ── Build a Team Score Card ──────────────────────────────────
function buildTeamCard(ranking, data) {
  const card = document.createElement('article');
  card.className = 'team-card';
  card.id = `team-card-${slugify(ranking.team)}`;
  card.setAttribute('aria-label', `${ranking.team} match results`);

  const games     = data.games || [];
  const known     = data.knownSchool !== false;
  const schedUrl  = data.scheduleUrl || null;
  const fetchErr  = data.error || null;

  // Header
  const header = document.createElement('div');
  header.className = 'team-card-header';
  header.setAttribute('role', 'button');
  header.setAttribute('tabindex', '0');
  header.setAttribute('aria-expanded', 'false');
  header.setAttribute('aria-controls', `games-list-${slugify(ranking.team)}`);

  header.innerHTML = `
    <div class="team-card-rank" aria-label="Ranked #${ranking.rank}">#${ranking.rank}</div>
    <div class="team-card-name">${escHtml(ranking.team)}</div>
    <div class="team-card-record" aria-label="Season record ${ranking.record}">${escHtml(ranking.record)}</div>
    ${schedUrl ? `<a href="${escAttr(schedUrl)}" class="team-schedule-link" target="_blank" rel="noopener" aria-label="Official schedule for ${escAttr(ranking.team)}" onclick="event.stopPropagation()">Schedule ↗</a>` : ''}
    <span class="team-card-chevron" aria-hidden="true">▼</span>
  `;

  // Games list container
  const gamesList = document.createElement('div');
  gamesList.className = 'games-list';
  gamesList.id = `games-list-${slugify(ranking.team)}`;

  // Scrape error warning
  if (fetchErr) {
    const errDiv = document.createElement('div');
    errDiv.className = 'unknown-school-warn';
    errDiv.innerHTML = `<span>⚠️</span> <span>Could not load schedule: <em>${escHtml(fetchErr)}</em>. Check the server console for details.</span>`;
    gamesList.appendChild(errDiv);
  }

  // Unknown school warning
  if (!known) {
    gamesList.appendChild(buildUnknownSchoolWarning(ranking.team));
  }

  if (games.length === 0 && known && !fetchErr) {
    const noGames = document.createElement('p');
    noGames.className = 'no-games';
    noGames.textContent = 'No matches found for this week.';
    gamesList.appendChild(noGames);
  }

  games.forEach((game) => {
    gamesList.appendChild(buildGameRow(game));
  });

  // Toggle expand/collapse
  const toggleExpand = () => {
    const expanded = card.classList.toggle('expanded');
    header.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    // Highlight corresponding ranking row
    document.querySelectorAll('.ranking-row').forEach(row => {
      row.classList.toggle('active', row.dataset.team === ranking.team && expanded);
    });
    updateToggleAllBtn();
  };

  header.addEventListener('click', toggleExpand);
  header.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleExpand(); }
  });

  card.appendChild(header);
  card.appendChild(gamesList);

  return card;
}

// ── Build a Single Game Row ──────────────────────────────────
function buildGameRow(game) {
  const row = document.createElement('div');
  row.className = 'game-row';
  row.setAttribute('role', 'listitem');

  const result   = (game.result || '').toUpperCase();
  const score    = game.score || '';
  const location = (game.location || 'Home').toLowerCase();

  const resultClass = result === 'W' ? 'win' : result === 'L' ? 'loss' : 'sched';
  const resultText  = result ? `${result}${score ? ', ' + score : ''}` : 'Scheduled';

  const locClass = location === 'home' ? 'home' : location === 'neutral' ? 'neutral' : 'away';
  const locLabel = location === 'home' ? 'Home' : location === 'neutral' ? 'Neutral' : 'Away';

  let linksHtml = '';
  if (game.boxScoreUrl) {
    linksHtml += `<a href="${escAttr(game.boxScoreUrl)}" class="game-link" target="_blank" rel="noopener" aria-label="Box score for game vs ${escAttr(game.opponent)}">📊 Box Score</a>`;
  }
  if (game.recapUrl) {
    linksHtml += `<a href="${escAttr(game.recapUrl)}" class="game-link recap" target="_blank" rel="noopener" aria-label="Recap for game vs ${escAttr(game.opponent)}">📝 Recap</a>`;
  }

  row.innerHTML = `
    <span class="game-date">${escHtml(game.date || '')}</span>
    <span class="game-vs" aria-hidden="true">vs</span>
    <span class="game-opponent">${escHtml(game.opponent || '')}</span>
    <span class="game-location ${locClass}" aria-label="Location: ${locLabel}">${locLabel}</span>
    <span class="game-result ${resultClass}" aria-label="Result: ${resultText}">${escHtml(resultText)}</span>
    <div class="game-links" aria-label="Verification links">${linksHtml}</div>
  `;

  return row;
}

// ── Build Unknown School Warning ─────────────────────────────
function buildUnknownSchoolWarning(teamName) {
  const wrap = document.createElement('div');
  wrap.className = 'unknown-school-warn';

  if (state.mode === 'static') {
    wrap.innerHTML = `
      <span>⚠️</span>
      <div style="flex:1">
        <strong>${escHtml(teamName)}</strong> — schedule URL not yet configured in <code>schools.json</code>.
      </div>
    `;
    return wrap;
  }

  const inputId  = `url-input-${slugify(teamName)}`;
  const btnId    = `url-save-btn-${slugify(teamName)}`;

  wrap.innerHTML = `
    <span>⚠️</span>
    <div style="flex:1">
      <strong>${escHtml(teamName)}</strong> — schedule URL not yet in database.
      Paste the official schedule URL to save it:
      <div class="url-input-row">
        <input
          id="${inputId}"
          class="url-input"
          type="url"
          placeholder="https://athleticsite.com/sports/womens-volleyball/schedule/2025"
          aria-label="Schedule URL for ${escAttr(teamName)}"
        />
        <button id="${btnId}" class="btn-save-url" aria-label="Save schedule URL for ${escAttr(teamName)}">Save</button>
      </div>
    </div>
  `;

  // Defer attaching listener until the DOM is live
  setTimeout(() => {
    const saveBtn = document.getElementById(btnId);
    const urlInput = document.getElementById(inputId);
    if (saveBtn && urlInput) {
      saveBtn.addEventListener('click', () => saveSchoolUrl(teamName, urlInput, wrap));
    }
  }, 0);

  return wrap;
}

// ── Save School URL to Backend ───────────────────────────────
async function saveSchoolUrl(teamName, inputEl, warnEl) {
  const url = inputEl.value.trim();
  if (!url) { showToast('Please enter a URL', 'error'); return; }

  try {
    const res = await fetch('/api/add-school', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: teamName, scheduleUrl: url })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    warnEl.remove();
    showToast(`✅ Saved URL for ${teamName}`, 'success');
  } catch (err) {
    showToast(`Failed to save: ${err.message}`, 'error');
  }
}

// ── Scroll to a Team's Card ──────────────────────────────────
function scrollToTeamCard(teamName) {
  const cardId = `team-card-${slugify(teamName)}`;
  const card   = document.getElementById(cardId);
  if (!card) return;

  card.scrollIntoView({ behavior: 'smooth', block: 'start' });

  // Auto-expand
  if (!card.classList.contains('expanded')) {
    card.querySelector('.team-card-header')?.click();
  }
}

// ── Expand/Collapse All Team Cards ───────────────────────────
function handleToggleAllClick() {
  const cards = scoresPanel.querySelectorAll('.team-card');
  if (!cards.length) return;

  // If any card is not expanded, expand all; otherwise collapse all
  const anyCollapsed = Array.from(cards).some(card => !card.classList.contains('expanded'));
  const shouldExpand = anyCollapsed;

  cards.forEach(card => {
    card.classList.toggle('expanded', shouldExpand);
    const header = card.querySelector('.team-card-header');
    if (header) {
      header.setAttribute('aria-expanded', shouldExpand ? 'true' : 'false');
    }
  });

  // Sync active state on ranking rows
  document.querySelectorAll('.ranking-row').forEach(row => {
    row.classList.toggle('active', shouldExpand);
  });

  updateToggleAllBtn();
}

function updateToggleAllBtn() {
  if (!toggleAllBtn) return;
  const cards = scoresPanel.querySelectorAll('.team-card');
  if (!cards.length) {
    toggleAllBtn.style.display = 'none';
    return;
  }
  toggleAllBtn.style.display = 'inline-flex';
  const allExpanded = Array.from(cards).every(card => card.classList.contains('expanded'));
  const icon = toggleAllBtn.querySelector('.toggle-icon');
  const text = toggleAllBtn.querySelector('.toggle-text');

  if (allExpanded) {
    if (icon) icon.textContent = '⤡';
    if (text) text.textContent = 'Collapse All';
    toggleAllBtn.setAttribute('aria-label', 'Collapse all match results');
  } else {
    if (icon) icon.textContent = '⤢';
    if (text) text.textContent = 'Expand All';
    toggleAllBtn.setAttribute('aria-label', 'Expand all match results');
  }
}

// ── View Switcher (Results / Upcoming Slate / Both) ─────────
function switchView(view) {
  state.activeView = view;
  if (tabResults) {
    tabResults.classList.toggle('active', view === 'results');
    tabResults.setAttribute('aria-selected', view === 'results');
  }
  if (tabSlate) {
    tabSlate.classList.toggle('active', view === 'slate');
    tabSlate.setAttribute('aria-selected', view === 'slate');
  }
  if (tabBoth) {
    tabBoth.classList.toggle('active', view === 'both');
    tabBoth.setAttribute('aria-selected', view === 'both');
  }

  if (view === 'results') {
    if (resultsSection) resultsSection.style.display = 'block';
    if (slateSection)   slateSection.style.display   = 'none';
  } else if (view === 'slate') {
    if (resultsSection) resultsSection.style.display = 'none';
    if (slateSection)   slateSection.style.display   = 'block';
  } else if (view === 'both') {
    if (resultsSection) resultsSection.style.display = 'block';
    if (slateSection)   slateSection.style.display   = 'block';
  }
}

// ── Fetch & Load Upcoming Slate ──────────────────────────────
async function loadUpcomingSlate() {
  if (slateLoadedCount) slateLoadedCount.textContent = 'Loading slate…';

  try {
    let url = `/api/slate?season=${encodeURIComponent(state.season)}&week=${encodeURIComponent(state.week)}`;
    if (state.slateStartDate) url += `&startDate=${state.slateStartDate}`;
    if (state.slateEndDate)   url += `&endDate=${state.slateEndDate}`;

    const res = await fetch(url);
    if (!res.ok) throw new Error(`Slate API error: ${res.status}`);

    const data = await res.json();
    state.slate = data.matches || [];
    renderUpcomingSlate(data);
  } catch (err) {
    console.error('Failed to load upcoming slate:', err);
    if (slateLoadedCount) slateLoadedCount.textContent = 'Failed to load';
    if (slateEmptyState) {
      slateEmptyState.style.display = 'block';
      slateEmptyState.innerHTML = `
        <div class="empty-icon">⚠️</div>
        <div class="empty-title">Failed to load slate</div>
        <p class="empty-desc">${escHtml(err.message || 'Unknown error occurred while generating upcoming matches.')}</p>
      `;
    }
  }
}

function clearSlatePanel() {
  state.slate = [];
  if (slateMatchesList) {
    slateMatchesList.innerHTML = '';
    slateMatchesList.style.display = 'none';
  }
  if (slateEmptyState) {
    slateEmptyState.style.display = 'block';
    slateEmptyState.innerHTML = `
      <div class="empty-icon">📋</div>
      <div class="empty-title">Loading upcoming matches…</div>
      <p class="empty-desc">Fetching schedules for the upcoming week across the Top 25 teams.</p>
    `;
  }
  if (slateLoadedCount) slateLoadedCount.textContent = '';
  if (slateDaterangeBadge) slateDaterangeBadge.style.display = 'none';
  if (slateBadge) slateBadge.style.display = 'none';
}

function renderUpcomingSlate(slateData) {
  if (!slateMatchesList || !slateEmptyState) return;
  slateMatchesList.innerHTML = '';

  const matches = slateData?.matches || [];
  const targetLabel = slateData?.nextWeekLabel || 'Next Week';
  const dateRange = slateData?.slateDateRange || '';

  // Update header titles & badges
  if (slateSectionTitle) {
    slateSectionTitle.textContent = `📋 Upcoming Match Slate — ${targetLabel}`;
  }
  if (slateDaterangeBadge) {
    if (dateRange && dateRange !== 'Season Completed') {
      slateDaterangeBadge.textContent = dateRange;
      slateDaterangeBadge.style.display = 'inline-block';
    } else {
      slateDaterangeBadge.style.display = 'none';
    }
  }

  if (!matches.length) {
    slateEmptyState.style.display = 'block';
    slateMatchesList.style.display = 'none';
    if (slateBadge) slateBadge.style.display = 'none';
    if (slateLoadedCount) slateLoadedCount.textContent = '0 matches';

    if (state.week === 'final' || dateRange === 'Season Completed') {
      slateEmptyState.innerHTML = `
        <div class="empty-icon">🏆</div>
        <div class="empty-title">Season Completed</div>
        <p class="empty-desc">Final poll loaded. No regular season matches remaining for this season.</p>
      `;
    } else {
      slateEmptyState.innerHTML = `
        <div class="empty-icon">📋</div>
        <div class="empty-title">No upcoming matches found</div>
        <p class="empty-desc">No scheduled matches were found for the Top 25 teams in ${escHtml(dateRange || 'the upcoming week')}.</p>
      `;
    }
    return;
  }

  slateEmptyState.style.display = 'none';
  slateMatchesList.style.display = 'grid';
  if (slateLoadedCount) slateLoadedCount.textContent = `${matches.length} matches`;
  if (slateBadge) {
    slateBadge.textContent = matches.length;
    slateBadge.style.display = 'inline-block';
  }

  // Sort by date, then time, then Top 25 rank
  const sorted = [...matches].sort((a, b) => {
    // 1. Date (ascending)
    const da = a.dateIso || '9999-99-99';
    const db = b.dateIso || '9999-99-99';
    if (da !== db) return da < db ? -1 : 1;

    // 2. Time (ascending, TBA/empty goes last)
    const ta = parseTimeToMinutes(a.time);
    const tb = parseTimeToMinutes(b.time);
    if (ta !== tb) return ta - tb;

    // 3. Primary rank (ascending — lower rank = higher ranked)
    const ra = a.primaryRank ?? 999;
    const rb = b.primaryRank ?? 999;
    return ra - rb;
  });

  slateMatchesList.innerHTML = sorted.map((m, idx) => renderSlateCard(m, idx)).join('');
}

function renderSlateCard(m, idx) {
  const isRankedMatchup = (m.homeRank !== null && m.homeRank !== undefined) && 
                          (m.awayRank !== null && m.awayRank !== undefined);
  let cardClass = isRankedMatchup ? 'slate-card slate-card--ranked' : 'slate-card';
  if (m.isCompleted) {
    cardClass += ' slate-card--completed';
  }

  // Format date display
  let dateText = m.date || '';
  if (m.dateIso) {
    try {
      const parts = m.dateIso.split('-');
      const d = new Date(parseInt(parts[0]), parseInt(parts[1]) - 1, parseInt(parts[2]));
      dateText = d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
    } catch {}
  }

  const timeText = m.time ? m.time : 'TBA';

  // Court badge
  let courtBadge = '';
  if (m.isNeutral) {
    courtBadge = '<span class="court-badge court-neutral">Neutral</span>';
  } else {
    courtBadge = `<span class="court-badge court-${(m.location || 'home').toLowerCase()}">${escHtml(m.location || 'Home')}</span>`;
  }

  const rankedBadge = isRankedMatchup
    ? '<span class="top25-clash-badge">🔥 Top 25 Clash</span>'
    : '';

  // Completed status chip vs Time chip
  let statusChip = '';
  if (m.isCompleted) {
    let cleanScore = (m.score || '').replace(/^[WL],\s*/i, '').replace(/,$/, '').trim();
    let scoreLabel = 'Final';
    if (cleanScore && /\d+[-–]\d+/.test(cleanScore)) {
      scoreLabel = `Final · ${cleanScore}`;
    } else if (m.result) {
      scoreLabel = `Final · ${m.result}`;
    }
    statusChip = `<span class="slate-status-chip status-final">${escHtml(scoreLabel)}</span>`;
  } else {
    statusChip = `<span class="slate-time-chip">⏰ ${escHtml(timeText)}</span>`;
  }

  const awaySeedBadge = (m.awaySeed !== null && m.awaySeed !== undefined) ? `<span class="slate-seed-badge">(${m.awaySeed})</span>` : '';
  const homeSeedBadge = (m.homeSeed !== null && m.homeSeed !== undefined) ? `<span class="slate-seed-badge">(${m.homeSeed})</span>` : '';
  const awayRankBadge = m.awayRank ? `<span class="slate-rank-badge">#${m.awayRank}</span>` : '';
  const homeRankBadge = m.homeRank ? `<span class="slate-rank-badge">#${m.homeRank}</span>` : '';

  // Scores for each team if completed
  const awayIsWinner = m.winner === 'away';
  const homeIsWinner = m.winner === 'home';

  let awayScoreHtml = '';
  let homeScoreHtml = '';

  if (m.awayScore !== null && m.awayScore !== undefined) {
    awayScoreHtml = `<span class="slate-set-score ${awayIsWinner ? 'winner' : 'loser'}">${m.awayScore}</span>`;
  }
  if (m.homeScore !== null && m.homeScore !== undefined) {
    homeScoreHtml = `<span class="slate-set-score ${homeIsWinner ? 'winner' : 'loser'}">${m.homeScore}</span>`;
  }

  // Links (box score / recap)
  let linksHtml = '';
  if (m.boxScoreUrl || m.recapUrl) {
    linksHtml = `
      <div class="slate-links">
        ${m.boxScoreUrl ? `<a href="${escAttr(m.boxScoreUrl)}" target="_blank" rel="noopener" class="slate-card-link">Box Score ↗</a>` : ''}
        ${m.recapUrl ? `<a href="${escAttr(m.recapUrl)}" target="_blank" rel="noopener" class="slate-card-link">Recap ↗</a>` : ''}
      </div>
    `;
  }

  return `
    <div class="${cardClass}" data-date="${escAttr(m.dateIso || '')}">
      <div class="slate-card-header">
        <div class="slate-header-left">
          <span class="slate-date-chip">📅 ${escHtml(dateText)}</span>
          ${statusChip}
        </div>
        <div class="slate-header-right">
          ${courtBadge}
          ${rankedBadge}
        </div>
      </div>

      <div class="slate-matchup">
        <!-- Away Team -->
        <div class="slate-team-row ${m.isNeutral ? '' : 'is-away'} ${awayIsWinner ? 'is-winner' : (m.isCompleted ? 'is-loser' : '')}">
          <div class="slate-team-info">
            <span class="court-role-label">${m.isNeutral ? 'Team' : 'Away'}</span>
            ${awaySeedBadge}
            ${awayRankBadge}
            <span class="slate-team-name">${escHtml(m.awayTeam)}</span>
          </div>
          ${awayScoreHtml}
        </div>

        <div class="slate-matchup-divider">
          <span class="slate-vs-text">${m.isNeutral ? 'vs' : 'at'}</span>
        </div>

        <!-- Home Team -->
        <div class="slate-team-row ${m.isNeutral ? '' : 'is-home'} ${homeIsWinner ? 'is-winner' : (m.isCompleted ? 'is-loser' : '')}">
          <div class="slate-team-info">
            <span class="court-role-label">${m.isNeutral ? 'Team' : 'Home'}</span>
            ${homeSeedBadge}
            ${homeRankBadge}
            <span class="slate-team-name">${escHtml(m.homeTeam)}</span>
          </div>
          ${homeScoreHtml}
        </div>
      </div>

      <div class="slate-card-footer">
        <span class="slate-primary-note">${
          m.roundName
            ? `🏆 ${escHtml(m.roundName)}${m.regionName && m.regionId !== 'main' && m.regionId !== 'final-four' ? ' · ' + escHtml(m.regionName) : ''}${m.broadcaster ? ' · 📺 ' + escHtml(m.broadcaster) : ''}`
            : `Top 25 Order Anchor: #${m.primaryRank} ${escHtml(m.primaryTeam)}`
        }</span>
        ${linksHtml}
      </div>
    </div>
  `;
}

// ── Utilities ────────────────────────────────────────────────

/** Parse a time string like "8:00 pm CT", "1:30 PM EDT", "6 pm CT" into minutes since midnight for sorting. */
function parseTimeToMinutes(timeStr) {
  if (!timeStr || timeStr.toLowerCase() === 'tba') return 9999; // TBA goes last
  const m = timeStr.match(/(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)/i);
  if (!m) return 9999;
  let hours = parseInt(m[1], 10);
  const mins = m[2] ? parseInt(m[2], 10) : 0;
  const ampm = m[3].replace(/\./g, '').toLowerCase();
  if (ampm === 'pm' && hours !== 12) hours += 12;
  if (ampm === 'am' && hours === 12) hours = 0;
  return hours * 60 + mins;
}

function clearScoresPanel() {
  const emptyState = document.getElementById('scores-empty-state');
  scoresPanel.innerHTML = '';
  state.teamScores  = {};
  pollInfoBar.style.display = 'none';
  if (toggleAllBtn) toggleAllBtn.style.display = 'none';
  rankingsCount.textContent = '';
  scoresLoadedCount.textContent = '';
  rankingsList.innerHTML = '<li style="padding:2rem;text-align:center;color:var(--c-text-muted);font-size:0.875rem;">Loading…</li>';
}

function setLoadingState(loading) {
  loadBtn.disabled = loading;
  loadBtn.classList.toggle('loading', loading);
}

function formatWeekLabel(week) {
  if (!week) return '';
  if (week.startsWith('tourn:')) {
    const slug = week.slice(6);
    if (slug === 'ncaa') return 'NCAA Championship';
    if (slug === 'all')  return 'All Postseason Brackets';
    const found = state.tournamentsList.find(t => t.slug === slug);
    return found ? `${found.name} Tournament` : `${slug.toUpperCase()} Tournament`;
  }
  if (week === 'preseason') return 'Preseason';
  if (week === 'final')     return 'Final Poll';
  return week.replace('week-', 'Week ');
}

function slugify(str) {
  return (str || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function escAttr(str) {
  return String(str).replace(/"/g, '&quot;');
}

function showToast(message, type = 'success') {
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  toastContainer.appendChild(toast);
  setTimeout(() => toast.remove(), 4000);
}

// ── JSON Fetch Helper (guards against SPA HTML fallback) ─────
async function fetchJson(url, options = {}) {
  const res = await fetch(url, options);
  const ct = (res.headers.get('content-type') || '').toLowerCase();
  if (!res.ok || !ct.includes('application/json')) {
    const err = new Error(`HTTP ${res.status}`);
    err.status = !res.ok ? res.status : 404;
    throw err;
  }
  return res.json();
}

// ── Static Cloud Mode: Manifest & Bundle Loading ─────────────
async function loadStaticManifest() {
  const manifest = await fetchJson(`/data/manifest.json?t=${Date.now()}`, { cache: 'no-cache' });
  state.manifest = manifest;

  if (manifest.seasons?.length) {
    const prevSeason = state.season || seasonSelect.value || '2026';
    seasonSelect.innerHTML = manifest.seasons
      .map(s => `<option value="${escAttr(s.value)}"${s.value === prevSeason ? ' selected' : ''}>${escHtml(s.label)}</option>`)
      .join('');
    state.season = seasonSelect.value;
  }

  applyWeekOptionsFromList(state.season, manifest.weeksBySeason?.[state.season]);
  applyTournamentOptionsFromList(state.season, manifest.tournamentsBySeason?.[state.season]);
}

function applyWeekOptionsFromList(season, weeks) {
  if (season !== state.season || !weeks?.length) return;
  const currentWeek = weekSelect.value || state.week || 'preseason';
  weekSelect.innerHTML = weeks
    .map(w => `<option value="${escAttr(w.value)}"${w.value === currentWeek ? ' selected' : ''}>${escHtml(w.label)}</option>`)
    .join('');
  weekSelect.value = currentWeek;
}

async function loadStaticWeekBundle(season, week) {
  let bundle;
  try {
    bundle = await fetchJson(
      `/data/${encodeURIComponent(season)}/${encodeURIComponent(week)}.json?t=${Date.now()}`,
      { cache: 'no-cache' }
    );
  } catch (err) {
    if (err.status === 404) {
      renderUncachedWeekPrompt(season, week);
      openScrapeModal({ season, week, force: false, isMissing: true });
      return;
    }
    throw err;
  }

  renderLoadedStaticBundle(bundle);
}

function renderLoadedStaticBundle(bundle) {
  state.currentBundleGeneratedAt = bundle.generatedAt || null;
  applyPollData(bundle.poll || {});

  // Render all 25 team score cards synchronously from bundle
  scoresPanel.innerHTML = '';
  state.teamScores = bundle.scoresByTeam || {};
  state.rankings.forEach((r) => {
    const teamData = state.teamScores[r.team] || { team: r.team, knownSchool: false, games: [] };
    scoresPanel.appendChild(buildTeamCard(r, teamData));
  });
  scoresLoadedCount.textContent = `${state.rankings.length} teams loaded`;
  updateToggleAllBtn();

  // Render upcoming slate
  const slateData = bundle.slate || { matches: [] };
  state.slate = slateData.matches || [];
  renderUpcomingSlate(slateData);
}

function renderUncachedWeekPrompt(season, week) {
  const weekLabel = formatWeekLabel(week);
  rankingsList.innerHTML = `
    <li style="padding:2rem 1.25rem; text-align:center; color:var(--c-text-muted); font-size:0.875rem;">
      <strong>${escHtml(season)} · ${escHtml(weekLabel)}</strong> has not been cached yet.
    </li>
  `;
  rankingsPanelSub.textContent = `${season} · ${weekLabel} (Not Cached)`;

  scoresPanel.innerHTML = `
    <div class="empty-state">
      <div class="empty-icon">☁️</div>
      <div class="empty-title">${escHtml(season)} · ${escHtml(weekLabel)} Not Cached Yet</div>
      <p class="empty-desc">
        This week hasn't been scraped yet. Trigger an on-demand GitHub Actions scrape to fetch the AVCA Top 25 rankings, team results, and upcoming slate.
      </p>
      <button type="button" class="btn-trigger-inline" id="inline-trigger-scrape-btn">
        ☁️ Scrape ${escHtml(weekLabel)} Now
      </button>
    </div>
  `;
  const inlineBtn = document.getElementById('inline-trigger-scrape-btn');
  if (inlineBtn) {
    inlineBtn.addEventListener('click', () => openScrapeModal({ season, week, force: false, isMissing: true }));
  }

  if (slateEmptyState) {
    slateEmptyState.style.display = 'block';
    slateEmptyState.innerHTML = `
      <div class="empty-icon">☁️</div>
      <div class="empty-title">Week Not Cached Yet</div>
      <p class="empty-desc">Trigger a cloud scrape to build the upcoming slate for ${escHtml(season)} · ${escHtml(weekLabel)}.</p>
    `;
  }
}

// ── Cloud Scrape Passcode Modal & Live Polling ───────────────
function openScrapeModal({ season, week, force, isMissing }) {
  if (!scrapeModal) return;
  state.pendingScrapeTarget = { season, week, force };

  const weekLabel = formatWeekLabel(week);
  if (scrapeModalDesc) {
    scrapeModalDesc.textContent = isMissing
      ? `${season} · ${weekLabel} hasn't been scraped yet. Enter your passcode to run the GitHub Actions scraper and publish the data (~60–90 seconds).`
      : `Re-scrape live match scores for ${season} · ${weekLabel} via GitHub Actions and publish updated data (~60–90 seconds).`;
  }

  if (scrapeModalError) {
    scrapeModalError.style.display = 'none';
    scrapeModalError.textContent = '';
  }

  const savedPin = localStorage.getItem(PASSCODE_STORAGE_KEY) || '';
  if (scrapePasscodeInput) {
    scrapePasscodeInput.value = savedPin;
  }
  if (scrapeSubmitBtn) {
    scrapeSubmitBtn.disabled = false;
    scrapeSubmitBtn.textContent = 'Start Scrape';
  }

  scrapeModal.style.display = 'flex';
  setTimeout(() => {
    if (savedPin && scrapeSubmitBtn) {
      scrapeSubmitBtn.focus();
    } else if (scrapePasscodeInput) {
      scrapePasscodeInput.focus();
    }
  }, 20);
}

function closeScrapeModal() {
  if (scrapeModal) scrapeModal.style.display = 'none';
}

async function handleScrapeFormSubmit(e) {
  e.preventDefault();
  const target = state.pendingScrapeTarget;
  if (!target) return;

  const passcode = scrapePasscodeInput ? scrapePasscodeInput.value : '';
  if (!passcode) return;

  if (scrapeSubmitBtn) {
    scrapeSubmitBtn.disabled = true;
    scrapeSubmitBtn.textContent = 'Triggering…';
  }
  if (scrapeModalError) scrapeModalError.style.display = 'none';

  try {
    const res = await fetch('/api/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        season: target.season,
        week: target.week,
        force: target.force,
        passcode
      })
    });

    const ct = (res.headers.get('content-type') || '').toLowerCase();
    const payload = ct.includes('application/json') ? await res.json() : null;

    if (!res.ok || !payload?.ok) {
      if (res.status === 401 || payload?.invalidPasscode) {
        localStorage.removeItem(PASSCODE_STORAGE_KEY);
      }
      const msg = payload?.error || `Webhook returned HTTP ${res.status}. Make sure Cloudflare Pages Functions are deployed.`;
      if (scrapeModalError) {
        scrapeModalError.textContent = msg;
        scrapeModalError.style.display = 'block';
      }
      return;
    }

    if (scrapeRememberCb?.checked) {
      localStorage.setItem(PASSCODE_STORAGE_KEY, passcode);
    } else {
      localStorage.removeItem(PASSCODE_STORAGE_KEY);
    }

    closeScrapeModal();
    showToast(`☁️ Cloud scrape started for ${target.season} · ${formatWeekLabel(target.week)}`, 'success');

    startScrapePolling({
      season: target.season,
      week: target.week,
      queuedAt: payload.queuedAt || new Date().toISOString(),
      previousGeneratedAt: target.force ? state.currentBundleGeneratedAt : null
    });
  } catch (err) {
    if (scrapeModalError) {
      scrapeModalError.textContent = `Network error: ${err.message}`;
      scrapeModalError.style.display = 'block';
    }
  } finally {
    if (scrapeSubmitBtn) {
      scrapeSubmitBtn.disabled = false;
      scrapeSubmitBtn.textContent = 'Start Scrape';
    }
  }
}

function stopScrapePolling() {
  if (state.scrapePollTimer) {
    clearInterval(state.scrapePollTimer);
    state.scrapePollTimer = null;
  }
  if (state.scrapeElapsedTimer) {
    clearInterval(state.scrapeElapsedTimer);
    state.scrapeElapsedTimer = null;
  }
  if (scrapeProgressBanner) scrapeProgressBanner.style.display = 'none';
}

function startScrapePolling({ season, week, queuedAt, previousGeneratedAt }) {
  stopScrapePolling();

  const startMs = Date.now();
  const weekLabel = formatWeekLabel(week);
  const queuedMs = Date.parse(queuedAt) || startMs;

  if (scrapeProgressBanner && scrapeProgressText && scrapeProgressElapsed) {
    scrapeProgressText.textContent = `⏳ Queued ${season} · ${weekLabel} scrape on GitHub Actions…`;
    scrapeProgressElapsed.textContent = '0:00';
    scrapeProgressBanner.style.display = 'flex';
  }

  state.scrapeElapsedTimer = setInterval(() => {
    const secs = Math.floor((Date.now() - startMs) / 1000);
    const m = Math.floor(secs / 60);
    const s = String(secs % 60).padStart(2, '0');
    if (scrapeProgressElapsed) scrapeProgressElapsed.textContent = `${m}:${s}`;
  }, 1000);

  const maxWaitMs = 210 * 1000; // 3.5 minutes max

  state.scrapePollTimer = setInterval(async () => {
    if (Date.now() - startMs > maxWaitMs) {
      stopScrapePolling();
      showToast('Scrape is still running or deploying — try clicking Load Rankings in a moment.', 'error');
      return;
    }

    // 1. Check GitHub Actions workflow status for live step feedback
    try {
      const statusData = await fetchJson(`/api/trigger?t=${Date.now()}`, { cache: 'no-cache' });
      const run = statusData?.latestRun;
      if (run && Date.parse(run.createdAt) >= queuedMs - 20000) {
        if (run.status === 'queued' && scrapeProgressText) {
          scrapeProgressText.textContent = `⏳ Waiting for GitHub Actions runner (${season} · ${weekLabel})…`;
        } else if (run.status === 'in_progress' && scrapeProgressText) {
          scrapeProgressText.textContent = `⚙️ Scraping AVCA & Top 25 schedules for ${season} · ${weekLabel}…`;
        } else if (run.status === 'completed') {
          if (run.conclusion && run.conclusion !== 'success') {
            stopScrapePolling();
            showToast(`Scrape finished without publishing — AVCA may not have released ${season} ${weekLabel} yet.`, 'error');
            return;
          }
          if (scrapeProgressText) {
            scrapeProgressText.textContent = `🚀 Scrape complete! Waiting for Cloudflare Pages to publish ${season} · ${weekLabel}…`;
          }
        }
      }
    } catch {
      // Ignore transient status errors
    }

    // 2. Check if the new static bundle is live on the CDN
    try {
      const isTourn = week.startsWith('tourn:');
      const tournSlug = isTourn ? week.slice(6) : null;
      const bundleUrl = isTourn
        ? `/data/${encodeURIComponent(season)}/tournaments/${encodeURIComponent(tournSlug)}.json?t=${Date.now()}`
        : `/data/${encodeURIComponent(season)}/${encodeURIComponent(week)}.json?t=${Date.now()}`;

      const bundle = await fetchJson(bundleUrl, { cache: 'no-cache' });
      const isFresh = !previousGeneratedAt || (bundle.generatedAt && bundle.generatedAt !== previousGeneratedAt);
      if (isFresh) {
        stopScrapePolling();
        await loadStaticManifest().catch(() => {});
        if (isTourn) {
          if (state.season === season && ((state.phase === 'ncaa' && tournSlug === 'ncaa') || (state.phase === 'conference' && state.conferenceSlug === tournSlug))) {
            renderTournamentData(bundle);
          }
        } else if (state.season === season && state.week === week) {
          renderLoadedStaticBundle(bundle);
        }
        showToast(`✅ ${season} · ${weekLabel} is live and loaded!`, 'success');
      }
    } catch {
      // Bundle not deployed yet; keep polling
    }
  }, 7000);
}

// ── Postseason Phase Toggle, Brackets & Tournament Slate ─────

function switchPhase(phase) {
  if (state.phase === phase) return;
  state.phase = phase;

  [
    [phaseBtnRegular, 'regular'],
    [phaseBtnConference, 'conference'],
    [phaseBtnNcaa, 'ncaa']
  ].forEach(([btn, p]) => {
    if (!btn) return;
    const active = p === phase;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });

  if (weekControlGroup) weekControlGroup.style.display = phase === 'regular' ? '' : 'none';
  if (confControlGroup) confControlGroup.style.display = phase === 'conference' ? '' : 'none';
  if (loadBtnLabel) {
    loadBtnLabel.textContent = phase === 'regular' ? 'Load Rankings' : 'Load Bracket';
  }

  if (phase === 'regular') {
    if (regularSeasonGrid) regularSeasonGrid.style.display = '';
    if (tournamentWorkspace) tournamentWorkspace.style.display = 'none';
    if (pollInfoBar && state.rankings.length) pollInfoBar.style.display = 'flex';
  } else {
    if (regularSeasonGrid) regularSeasonGrid.style.display = 'none';
    if (pollInfoBar) pollInfoBar.style.display = 'none';
    if (tournamentWorkspace) tournamentWorkspace.style.display = 'block';
    handleLoadClick();
  }
}

async function refreshTournamentOptions(season) {
  try {
    if (state.mode === 'static') {
      const list = state.manifest?.tournamentsBySeason?.[season];
      if (list) applyTournamentOptionsFromList(season, list);
      return;
    }
    const data = await fetchJson(`/api/tournaments?season=${encodeURIComponent(season)}`);
    applyTournamentOptionsFromList(season, data.tournaments);
  } catch {
    // Keep existing options on error
  }
}

function applyTournamentOptionsFromList(season, tournaments) {
  if (season !== state.season || !Array.isArray(tournaments) || !confSelect) return;
  state.tournamentsList = tournaments;

  const confs = tournaments.filter(t => t.type === 'conference');
  const power4 = confs.filter(c => c.category === 'Power 4');
  const multiBid = confs.filter(c => c.category !== 'Power 4');

  // Prefer keeping current conference if valid; if current had no tournament on initial switch, keep user choice if present
  const validSlugs = new Set(confs.map(c => c.slug));
  let selectedSlug = state.conferenceSlug;
  if (!validSlugs.has(selectedSlug)) {
    const firstActive = confs.find(c => c.hasTournament);
    selectedSlug = firstActive ? firstActive.slug : (confs[0]?.slug || 'big-ten');
    state.conferenceSlug = selectedSlug;
  }

  const renderOpts = (arr) => arr
    .map(c => `<option value="${escAttr(c.slug)}"${c.slug === selectedSlug ? ' selected' : ''}>${escHtml(c.label)}</option>`)
    .join('');

  confSelect.innerHTML = `
    <optgroup label="Power 4 Conferences">${renderOpts(power4)}</optgroup>
    <optgroup label="Multi-Bid Conferences">${renderOpts(multiBid)}</optgroup>
  `;
  confSelect.value = selectedSlug;
}

async function loadTournamentData(season, slug) {
  if (tournamentBracketPanel) {
    tournamentBracketPanel.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">🏆</div>
        <div class="empty-title">Loading bracket…</div>
        <p class="empty-desc">Fetching single-elimination bracket and match results.</p>
      </div>
    `;
  }

  let data;
  if (state.mode === 'static') {
    try {
      data = await fetchJson(
        `/data/${encodeURIComponent(season)}/tournaments/${encodeURIComponent(slug)}.json?t=${Date.now()}`,
        { cache: 'no-cache' }
      );
    } catch (err) {
      if (err.status === 404) {
        renderUncachedTournamentPrompt(season, slug);
        openScrapeModal({ season, week: `tourn:${slug}`, force: false, isMissing: true });
        return;
      }
      throw err;
    }
  } else {
    data = await fetchJson(`/api/tournament?season=${encodeURIComponent(season)}&slug=${encodeURIComponent(slug)}`);
    refreshTournamentOptions(season);
  }

  renderTournamentData(data);
}

function renderUncachedTournamentPrompt(season, slug) {
  const label = formatWeekLabel(`tourn:${slug}`);
  if (tournamentHero) tournamentHero.style.display = 'none';
  if (tournamentSubbar) tournamentSubbar.style.display = 'none';
  if (tournamentSlateSection) tournamentSlateSection.style.display = 'none';
  if (tournamentBracketSection) tournamentBracketSection.style.display = 'block';

  if (tournamentBracketPanel) {
    tournamentBracketPanel.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">☁️</div>
        <div class="empty-title">${escHtml(season)} · ${escHtml(label)} Not Cached Yet</div>
        <p class="empty-desc">
          Trigger an on-demand GitHub Actions scrape to build and publish this tournament bracket.
        </p>
        <button type="button" class="btn-trigger-inline" id="inline-trigger-tourn-btn">
          ☁️ Scrape ${escHtml(label)} Now
        </button>
      </div>
    `;
    document.getElementById('inline-trigger-tourn-btn')?.addEventListener('click', () => {
      openScrapeModal({ season, week: `tourn:${slug}`, force: false, isMissing: true });
    });
  }
}

function renderTournamentData(tourn) {
  state.currentTournament = tourn;
  state.currentBundleGeneratedAt = tourn.generatedAt || null;
  state.tournamentRoundFilter = 'all';

  // Hero header
  if (tournamentHero) {
    tournamentHero.style.display = 'flex';
    if (tournamentCatPill) {
      tournamentCatPill.textContent = tourn.type === 'ncaa'
        ? 'National Championship'
        : `${tourn.category || 'Conference'} Championship`;
    }
    if (tournamentDatesPill) {
      if (tourn.dateRange && !tourn.noTournament) {
        tournamentDatesPill.textContent = `📅 ${tourn.dateRange}`;
        tournamentDatesPill.style.display = 'inline-flex';
      } else {
        tournamentDatesPill.style.display = 'none';
      }
    }
    if (tournamentTitleEl) tournamentTitleEl.textContent = tourn.title || 'Tournament Bracket';
    if (tournamentSubtitleEl) tournamentSubtitleEl.textContent = tourn.subtitle || '';

    if (tournamentChampCard && tournamentChampTeam && tournamentChampLabel) {
      if (tourn.champion) {
        tournamentChampLabel.textContent = tourn.type === 'ncaa' ? 'National Champion' : 'Tournament Champion (AQ)';
        tournamentChampTeam.textContent = tourn.champion;
        tournamentChampCard.style.display = 'flex';
      } else {
        tournamentChampCard.style.display = 'none';
      }
    }

    if (tournamentRefreshBtn) {
      tournamentRefreshBtn.style.display = (state.mode === 'static' && !tourn.noTournament) ? 'inline-flex' : 'none';
    }
  }

  // Handle conferences without a postseason tournament in that season
  if (tourn.noTournament) {
    if (tournamentSubbar) tournamentSubbar.style.display = 'none';
    if (tournamentSlateSection) tournamentSlateSection.style.display = 'none';
    if (tournamentBracketSection) tournamentBracketSection.style.display = 'block';
    if (tournamentBracketPanel) {
      tournamentBracketPanel.innerHTML = `
        <div class="empty-state no-tournament-card">
          <div class="empty-icon">🏅</div>
          <div class="empty-title">Regular-Season Automatic Qualifier</div>
          <p class="empty-desc">${escHtml(tourn.noTournamentNote || 'This conference awards its NCAA automatic bid via regular-season standings without a postseason tournament.')}</p>
          <button type="button" class="btn-trigger-inline" id="jump-to-ncaa-btn">
            🏆 View ${escHtml(tourn.season)} NCAA Championship Bracket →
          </button>
        </div>
      `;
      document.getElementById('jump-to-ncaa-btn')?.addEventListener('click', () => switchPhase('ncaa'));
    }
    return;
  }

  const matches = tourn.matches || [];
  if (tournSlateBadge) {
    if (matches.length) {
      tournSlateBadge.textContent = matches.length;
      tournSlateBadge.style.display = 'inline-block';
    } else {
      tournSlateBadge.style.display = 'none';
    }
  }

  const regions = tourn.regions || [];
  const validRegionIds = new Set(regions.map(r => r.id));
  if (!state.activeRegionId || !validRegionIds.has(state.activeRegionId)) {
    state.activeRegionId = tourn.defaultRegionId && validRegionIds.has(tourn.defaultRegionId)
      ? tourn.defaultRegionId
      : (regions[0]?.id || 'main');
  }

  if (tournamentSubbar) {
    tournamentSubbar.style.display = 'flex';
  }

  renderTournamentRegionTabs(regions);
  renderActiveTournamentRegion();
  renderTournamentSlate();
  applyTournamentViewVisibility();
}

function renderTournamentRegionTabs(regions) {
  if (!tournamentRegionTabs) return;
  if (!regions || regions.length <= 1) {
    tournamentRegionTabs.innerHTML = '';
    tournamentRegionTabs.style.display = 'none';
    return;
  }

  tournamentRegionTabs.style.display = 'flex';
  // Put Final Four tab first for intuitive Championship overview, followed by Regions 1..4
  const ordered = [
    ...regions.filter(r => r.id === 'final-four'),
    ...regions.filter(r => r.id !== 'final-four')
  ];

  tournamentRegionTabs.innerHTML = ordered.map(reg => {
    const active = reg.id === state.activeRegionId;
    const icon = reg.id === 'final-four' ? '🏆 ' : '';
    return `
      <button
        type="button"
        class="region-tab-btn ${active ? 'active' : ''}"
        data-region="${escAttr(reg.id)}"
        role="tab"
        aria-selected="${active ? 'true' : 'false'}"
      >
        ${icon}${escHtml(reg.name)}
      </button>
    `;
  }).join('');

  tournamentRegionTabs.querySelectorAll('.region-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      state.activeRegionId = btn.dataset.region;
      renderTournamentRegionTabs(regions);
      renderActiveTournamentRegion();
      if (state.tournamentView !== 'bracket') {
        switchTournamentView('bracket');
      }
    });
  });
}

function switchTournamentView(view) {
  state.tournamentView = view;
  applyTournamentViewVisibility();
}

function applyTournamentViewVisibility() {
  const isBracket = state.tournamentView === 'bracket';
  if (tournTabBracket) {
    tournTabBracket.classList.toggle('active', isBracket);
    tournTabBracket.setAttribute('aria-selected', isBracket ? 'true' : 'false');
  }
  if (tournTabSlate) {
    tournTabSlate.classList.toggle('active', !isBracket);
    tournTabSlate.setAttribute('aria-selected', !isBracket ? 'true' : 'false');
  }
  if (tournamentBracketSection) tournamentBracketSection.style.display = isBracket ? 'block' : 'none';
  if (tournamentSlateSection)   tournamentSlateSection.style.display   = isBracket ? 'none'  : 'block';
}

function renderActiveTournamentRegion() {
  if (!tournamentBracketPanel || !state.currentTournament) return;
  const tourn = state.currentTournament;
  const regions = tourn.regions || [];
  const region = regions.find(r => r.id === state.activeRegionId) || regions[0];

  if (!region || !region.rounds?.length) {
    tournamentBracketPanel.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">📋</div>
        <div class="empty-title">Bracket Pairings TBA</div>
        <p class="empty-desc">Matches for this tournament have not been posted yet.</p>
      </div>
    `;
    return;
  }

  // When viewing NCAA Final Four, also display clickable Regional Champion summary cards
  let regionalSummaryHtml = '';
  if (tourn.type === 'ncaa' && region.id === 'final-four') {
    const subRegions = regions.filter(r => r.id !== 'final-four');
    regionalSummaryHtml = `
      <div class="ff-regions-overview">
        ${subRegions.map(sr => `
          <button type="button" class="ff-region-card" data-jump-region="${escAttr(sr.id)}">
            <span class="ff-region-title">${escHtml(sr.name)}</span>
            <span class="ff-region-winner">
              ${sr.regionalChampion ? `🏆 ${escHtml(sr.regionalChampion)}` : (sr.topSeedTeam ? `#1 Seed: ${escHtml(sr.topSeedTeam)}` : 'In Progress')}
            </span>
            <span class="ff-region-cta">View 16-Team Region →</span>
          </button>
        `).join('')}
      </div>
    `;
  }

  // Collect match IDs present in this region to draw clean connector stubs
  const regionMatchIds = new Set();
  const fedMatchIds = new Set();
  region.rounds.forEach(rnd => {
    (rnd.matches || []).forEach(m => regionMatchIds.add(m.id));
  });
  region.rounds.forEach(rnd => {
    (rnd.matches || []).forEach(m => {
      if (m.nextMatchId && regionMatchIds.has(m.nextMatchId)) {
        fedMatchIds.add(m.nextMatchId);
      }
    });
  });

  const totalRows = Math.max(2, region.totalGridRows || 2);
  const colsCount = region.rounds.length;

  const columnsHtml = region.rounds.map((rnd) => {
    const matches = rnd.matches || [];
    const cardsHtml = matches.map(m => renderBracketMatchNode(m, regionMatchIds, fedMatchIds)).join('');
    return `
      <div class="bracket-round-col">
        <div class="bracket-round-header">
          <span class="bracket-round-name">${escHtml(rnd.name)}</span>
          <span class="bracket-round-count">${matches.length} ${matches.length === 1 ? 'match' : 'matches'}</span>
        </div>
        <div class="bracket-round-grid" style="--total-rows:${totalRows};">
          ${cardsHtml}
        </div>
      </div>
    `;
  }).join('');

  tournamentBracketPanel.innerHTML = `
    ${regionalSummaryHtml}
    <div class="bracket-scroll-wrap">
      <div class="bracket-columns" style="--round-cols:${colsCount};">
        ${columnsHtml}
      </div>
    </div>
  `;

  tournamentBracketPanel.querySelectorAll('[data-jump-region]').forEach(btn => {
    btn.addEventListener('click', () => {
      state.activeRegionId = btn.dataset.jumpRegion;
      renderTournamentRegionTabs(regions);
      renderActiveTournamentRegion();
    });
  });
}

function renderBracketMatchNode(m, regionMatchIds, fedMatchIds) {
  const feedsInRegion = Boolean(m.nextMatchId && regionMatchIds.has(m.nextMatchId));
  const hasFeeder = fedMatchIds.has(m.id);

  let cls = 'bracket-match';
  if (m.isCompleted) cls += ' is-completed';
  if (feedsInRegion) cls += ` feeds-next feeds-${escAttr(m.nextSlot || 'top')}`;
  if (hasFeeder)     cls += ' has-feeder';

  const top = m.topTeam || { name: 'TBD' };
  const bot = m.bottomTeam || { name: 'TBD' };

  // Detect seed upset (higher seed number or unseeded beating a seeded team)
  let isUpset = false;
  if (m.isCompleted && (top.seed || bot.seed)) {
    const winTeam = top.isWinner ? top : (bot.isWinner ? bot : null);
    const loseTeam = top.isWinner ? bot : (bot.isWinner ? top : null);
    if (winTeam && loseTeam && loseTeam.seed) {
      if (!winTeam.seed || winTeam.seed > loseTeam.seed) {
        isUpset = true;
      }
    }
  }

  const metaLeft = m.date && m.date !== 'TBA'
    ? `${escHtml(m.date)}${!m.isCompleted && m.time && m.time !== 'TBA' ? ' · ' + escHtml(m.time) : ''}`
    : escHtml(m.time || 'TBA');

  const tvBadge = m.broadcaster ? `<span class="bracket-tv-pill">${escHtml(m.broadcaster)}</span>` : '';
  const upsetBadge = isUpset ? `<span class="bracket-upset-pill" title="Seed Upset">⚡ Upset</span>` : '';
  const statusOrLink = m.gameUrl
    ? `<a href="${escAttr(m.gameUrl)}" target="_blank" rel="noopener" class="bracket-box-link">${m.isCompleted ? 'Final ↗' : 'Info ↗'}</a>`
    : `<span class="bracket-status-label">${m.isCompleted ? 'Final' : ''}</span>`;

  const rowStyle = `grid-row: ${m.gridRowStart || 1} / ${m.gridRowEnd || 3};`;

  return `
    <article class="${cls}" style="${rowStyle}" data-match-id="${escAttr(m.id)}">
      <div class="bracket-match-meta">
        <span class="bracket-meta-date">${metaLeft}</span>
        <div class="bracket-meta-right">
          ${upsetBadge}
          ${tvBadge}
          ${statusOrLink}
        </div>
      </div>
      ${renderBracketTeamRow(top, m.isCompleted)}
      ${renderBracketTeamRow(bot, m.isCompleted)}
    </article>
  `;
}

function renderBracketTeamRow(team, matchCompleted) {
  const isTbd = !team.name || team.name === 'TBD';
  let rowCls = 'bracket-team-row';
  if (isTbd) rowCls += ' is-tbd';
  else if (team.isWinner) rowCls += ' is-winner';
  else if (matchCompleted) rowCls += ' is-loser';

  const seedHtml = (team.seed !== null && team.seed !== undefined)
    ? `<span class="bracket-seed" title="Tournament Seed ${team.seed}">${team.seed}</span>`
    : '';
  const rankHtml = (team.avcaRank !== null && team.avcaRank !== undefined)
    ? `<span class="bracket-avca-rank" title="AVCA Ranked #${team.avcaRank}">#${team.avcaRank}</span>`
    : '';
  const scoreHtml = (team.score !== null && team.score !== undefined)
    ? `<span class="bracket-score">${team.score}</span>`
    : '';

  return `
    <div class="${rowCls}">
      <div class="bracket-team-main">
        ${seedHtml}
        ${rankHtml}
        <span class="bracket-team-name" title="${escAttr(team.name || 'TBD')}">${escHtml(team.name || 'TBD')}</span>
      </div>
      ${scoreHtml}
    </div>
  `;
}

function renderTournamentSlate() {
  if (!tournamentSlateList || !state.currentTournament) return;
  const allMatches = state.currentTournament.matches || [];

  // Build ordered round filter pills
  if (tournamentRoundFilters) {
    const roundsMap = new Map();
    allMatches.forEach(m => {
      const key = String(m.roundNumber || m.roundName || 'all');
      if (!roundsMap.has(key)) {
        roundsMap.set(key, { key, name: m.roundName || `Round ${key}`, count: 0, order: m.roundNumber || 99 });
      }
      roundsMap.get(key).count += 1;
    });

    const roundItems = [...roundsMap.values()].sort((a, b) => a.order - b.order);
    if (roundItems.length > 1) {
      tournamentRoundFilters.style.display = 'flex';
      const pills = [
        { key: 'all', name: 'All Rounds', count: allMatches.length },
        ...roundItems
      ];
      tournamentRoundFilters.innerHTML = pills.map(p => `
        <button
          type="button"
          class="round-filter-pill ${state.tournamentRoundFilter === p.key ? 'active' : ''}"
          data-round-filter="${escAttr(p.key)}"
        >
          ${escHtml(p.name)} <span class="pill-count">${p.count}</span>
        </button>
      `).join('');

      tournamentRoundFilters.querySelectorAll('.round-filter-pill').forEach(btn => {
        btn.addEventListener('click', () => {
          state.tournamentRoundFilter = btn.dataset.roundFilter;
          renderTournamentSlate();
        });
      });
    } else {
      tournamentRoundFilters.innerHTML = '';
      tournamentRoundFilters.style.display = 'none';
    }
  }

  const filtered = state.tournamentRoundFilter === 'all'
    ? allMatches
    : allMatches.filter(m => String(m.roundNumber || m.roundName) === state.tournamentRoundFilter);

  if (!filtered.length) {
    tournamentSlateList.innerHTML = `
      <div class="empty-state" style="grid-column:1/-1;">
        <div class="empty-icon">📋</div>
        <div class="empty-title">No matches in this round</div>
      </div>
    `;
    return;
  }

  const sorted = [...filtered].sort((a, b) => {
    const da = a.dateIso || '9999-99-99';
    const db = b.dateIso || '9999-99-99';
    if (da !== db) return da < db ? -1 : 1;
    const ta = parseTimeToMinutes(a.time);
    const tb = parseTimeToMinutes(b.time);
    if (ta !== tb) return ta - tb;
    return (a.primaryRank ?? 999) - (b.primaryRank ?? 999);
  });

  tournamentSlateList.innerHTML = sorted.map((m, idx) => renderSlateCard(m, idx)).join('');
}

// ── Refresh Week Options with Cached Poll Dates ──────────────
async function refreshWeekOptions(season) {
  try {
    if (state.mode === 'static') {
      const manifest = await fetchJson(`/data/manifest.json?t=${Date.now()}`, { cache: 'no-cache' }).catch(() => state.manifest);
      if (manifest) {
        state.manifest = manifest;
        applyWeekOptionsFromList(season, manifest.weeksBySeason?.[season]);
      }
      return;
    }

    const data = await fetchJson(`/api/weeks?season=${encodeURIComponent(season)}`);
    applyWeekOptionsFromList(season, data.weeks);
  } catch {
    // Keep existing options on error
  }
}

// ── Initial Page Load: Detect Local vs Static Cloud Mode ─────
(async function init() {
  const forceStatic = new URLSearchParams(window.location.search).get('mode') === 'static';

  if (!forceStatic) {
    try {
      const data = await fetchJson('/api/seasons');
      if (data.seasons?.length) {
        state.mode = 'local';
        seasonSelect.innerHTML = data.seasons
          .map(s => `<option value="${escAttr(s.value)}"${s.value === '2026' ? ' selected' : ''}>${escHtml(s.label)}</option>`)
          .join('');
        state.season = seasonSelect.value;
        await Promise.all([
          refreshWeekOptions(state.season),
          refreshTournamentOptions(state.season)
        ]);
        return;
      }
    } catch {
      // Fall through to static cloud mode
    }
  }

  try {
    state.mode = 'static';
    await loadStaticManifest();
  } catch (err) {
    console.warn('Static manifest not found; falling back to default selects:', err);
  }
})();
