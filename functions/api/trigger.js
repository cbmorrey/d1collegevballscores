/**
 * Cloudflare Pages Function: /api/trigger
 *
 * POST /api/trigger  — Validates passcode & inputs, then dispatches .github/workflows/scrape.yml
 * GET  /api/trigger  — Returns status of the most recent scrape.yml workflow run for live UI polling
 *
 * Required Cloudflare Pages Environment Variables (Settings -> Environment variables):
 *   - SCRAPE_PASSCODE : Secret PIN/passcode required to trigger on-demand scrapes
 *   - GITHUB_TOKEN    : Fine-grained GitHub PAT with "Actions: Read and write" on GITHUB_REPO
 *   - GITHUB_REPO     : "owner/repo" (e.g. "brad/d1collegevballscores")
 * Optional:
 *   - GITHUB_BRANCH   : Defaults to "main"
 */

const VALID_WEEKS = new Set([
  'preseason',
  'week-1', 'week-2', 'week-3', 'week-4', 'week-5',
  'week-6', 'week-7', 'week-8', 'week-9', 'week-10',
  'week-11', 'week-12', 'week-13', 'week-14', 'week-15',
  'final',
  'tourn:ncaa', 'tourn:all',
  'tourn:big-ten', 'tourn:sec', 'tourn:big-east', 'tourn:big-west',
  'tourn:american', 'tourn:sun-belt', 'tourn:mountain-west', 'tourn:mvc', 'tourn:cusa',
  'tourn:acc', 'tourn:big-12', 'tourn:wcc'
]);

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store'
    }
  });
}

async function verifyPasscode(provided, expected) {
  const enc = new TextEncoder();
  const a = new Uint8Array(await crypto.subtle.digest('SHA-256', enc.encode(String(provided ?? ''))));
  const b = new Uint8Array(await crypto.subtle.digest('SHA-256', enc.encode(String(expected ?? ''))));
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

export async function onRequestPost(context) {
  const { request, env } = context;

  if (!env.SCRAPE_PASSCODE || !env.GITHUB_TOKEN || !env.GITHUB_REPO) {
    return jsonResponse(
      { error: 'Server webhook is missing SCRAPE_PASSCODE, GITHUB_TOKEN, or GITHUB_REPO environment variables.' },
      500
    );
  }

  let payload;
  try {
    payload = await request.json();
  } catch {
    return jsonResponse({ error: 'Invalid JSON body.' }, 400);
  }

  const season = String(payload?.season ?? '').trim();
  const week = String(payload?.week ?? '').trim();
  const passcode = String(payload?.passcode ?? '');
  const force = Boolean(payload?.force);

  if (!/^20\d{2}$/.test(season)) {
    return jsonResponse({ error: 'Invalid season parameter.' }, 400);
  }
  if (!VALID_WEEKS.has(week)) {
    return jsonResponse({ error: 'Invalid week parameter.' }, 400);
  }

  const validPin = await verifyPasscode(passcode, env.SCRAPE_PASSCODE);
  if (!validPin) {
    return jsonResponse({ error: 'Incorrect passcode.', invalidPasscode: true }, 401);
  }

  const branch = env.GITHUB_BRANCH || 'main';
  const ghUrl = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/scrape.yml/dispatches`;

  const ghRes = await fetch(ghUrl, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${env.GITHUB_TOKEN}`,
      'Accept': 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'd1collegevballscores-pages-webhook',
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({
      ref: branch,
      inputs: {
        season,
        week,
        force: force ? 'true' : 'false'
      }
    })
  });

  if (!ghRes.ok) {
    const errText = await ghRes.text().catch(() => '');
    return jsonResponse(
      { error: `GitHub API returned ${ghRes.status}. Check GITHUB_TOKEN permissions and GITHUB_REPO.`, details: errText.slice(0, 200) },
      502
    );
  }

  return jsonResponse({
    ok: true,
    queuedAt: new Date().toISOString(),
    season,
    week,
    force
  });
}

export async function onRequestGet(context) {
  const { env } = context;

  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
    return jsonResponse({ ok: false, configured: false }, 200);
  }

  const ghUrl = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/scrape.yml/runs?per_page=3`;
  const ghRes = await fetch(ghUrl, {
    headers: {
      'Authorization': `Bearer ${env.GITHUB_TOKEN}`,
      'Accept': 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'd1collegevballscores-pages-webhook'
    }
  });

  if (!ghRes.ok) {
    return jsonResponse({ ok: false, status: ghRes.status }, 200);
  }

  const data = await ghRes.json();
  const latest = data?.workflow_runs?.[0];
  if (!latest) {
    return jsonResponse({ ok: true, latestRun: null }, 200);
  }

  return jsonResponse({
    ok: true,
    latestRun: {
      id: latest.id,
      status: latest.status,           // 'queued' | 'in_progress' | 'completed'
      conclusion: latest.conclusion,   // 'success' | 'failure' | 'cancelled' | null
      createdAt: latest.created_at,
      updatedAt: latest.updated_at,
      displayTitle: latest.display_title
    }
  });
}
