#!/bin/bash
# Velluto SEO bot — daily pipeline.
# Hardened: no single step aborts the chain, persistence (commit+push) ALWAYS
# runs, and every step is logged with a timestamp (cron appends to /var/log/seo-bot.log).
# Note: intentionally no `set -e` — one failing step must not kill the rest.
cd /root/velluto/velluto-seo-bot || exit 1

FAILED=()
log()  { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }
step() { local msg="$1"; shift; log "▶ $msg"; if "$@"; then return 0; else log "✗ step failed (continuing): $msg"; FAILED+=("$msg"); return 0; fi; }

log "[SEO Bot] Starting"

# Sync latest code first. --rebase --autostash tolerates leftover local changes;
# on any failure we abort a half-done rebase and continue on local code.
git pull --rebase --autostash origin main \
  || { git rebase --abort 2>/dev/null; log "✗ git pull failed — running on local code"; }

source venv/bin/activate

# Shopify (current auth): mint a fresh ~24h Admin API token from client_id+secret
# and export it so every downstream script inherits a valid token. No static token.
export SHOPIFY_TOKEN="$(python3 mint_shopify_token.py 2>>/var/log/seo-bot.log)"
if [ -n "$SHOPIFY_TOKEN" ]; then
  log "✓ Shopify token minted (${SHOPIFY_TOKEN:0:6}…)"
else
  log "✗ Shopify token mint failed — check SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET in .env"
  FAILED+=("Shopify token mint failed")
fi

step "generate + publish article"  python3 seo_bot.py
# Paused 2026-11-30: Reddit is handled by an agent that reports back by replying to the Seeding-Ziele
# mail (scripts/seeding_feedback.py, verb `log`). This step never posted (no Reddit credentials) and
# must not post in parallel with the agent. Restore the line to re-enable.
# step "backlinks (reddit)"          python3 link_builder.py
# Pinterest paused: posting needs boards:write, which Pinterest only grants with
# Standard access (app-review + demo video) — a poor fit for a headless single-
# account bot. Re-enable by uncommenting once Standard access is approved.
# step "pinterest"                   python3 pinterest_poster.py
step "seo optimizer"               python3 seo_optimizer.py
step "ctr optimizer"               python3 ctr_optimizer.py
step "content retrofit (28d gate)" python3 content_retrofit.py
step "geo monitor"                 python3 geo_monitor.py
step "perplexity geo (7d gate)"    python3 scripts/perplexity_monitor.py
step "chatgpt geo (7d gate)"       python3 scripts/chatgpt_monitor.py
step "gemini geo (7d gate)"        python3 scripts/gemini_monitor.py
# Standing offer (30-day trial) on the blog pages the AI engines already cite; no-op
# until a monitor has recorded a cited page. Idempotent, no LLM.
step "strengthen cited pages"      python3 scripts/strengthen_cited_pages.py --apply
step "geo summary (daily)"        python3 scripts/geo_summary.py
# GEO gaps -> keyword queue, semi-automatic: max 3 keywords per week, filtered by the queue
# rules; operator strikes one by replying "streichen <keyword>" to the daily report.
step "geo gap keywords (7d gate)"  python3 scripts/geo_gap_keywords.py
# Content pruning audit (weekly, REPORT ONLY): keep / improve / merge / prune per article,
# 90-day GSC. Output data/content_pruning.json + docs/content_pruning.md; a human decides.
step "content pruning audit (7d gate)" python3 scripts/content_pruning.py
step "legal watchdog (7d gate)"    python3 scripts/legal_watchdog.py
step "gsc gemini probe"            python3 scripts/gsc_gemini_probe.py
step "gsc long queries (7d gate)"  python3 scripts/gsc_long_queries.py
step "gsc mail watch (7d gate)"    python3 scripts/gsc_mail_watch.py
# Orphan repair is mechanical (no LLM, no cost), idempotent, and self-limiting:
# once an orphan has inbound links it stops being an orphan, so a daily run is a
# cheap no-op except right after a repair/publish changed the link graph.
step "orphan links (daily)"        python3 scripts/fix_orphan_links.py --apply --max-sources 2
# Conversion door: a compact StradaPro card early in the top-traffic articles.
# Idempotent (HTML marker); targets follow gsc_data.json, so a page that climbs
# into the top spots gets its card on the next morning run automatically.
step "product module (daily)"      python3 scripts/product_module.py --apply
# Renames and merges compose into redirect chains over time; this keeps every
# 301 pointing at its final destination. Idempotent, no LLM, 3 REST calls.
step "flatten redirects (daily)"   python3 scripts/flatten_redirect_chains.py --apply
# Removes the bot's own marked limited-offer paragraphs once their end date has
# passed (config/active_offers.yml). A no-op until the first offer expires.
step "offer expiry (daily)"       python3 scripts/offer_expiry.py --apply
# Night Glow is out of the SEO automation (2026-11-30): strip the old gift-article paragraph and
# list articles that still mention it. Idempotent, no LLM.
step "remove night glow (daily)"   python3 scripts/remove_night_glow.py --apply
# One-off (2026-12-16): rewrite the 4 winter articles that carried glasses cards, in
# place (same URL), then re-translate. State in data/winter_rewrite_state.json; a no-op once done.
step "winter rewrite (one-off)"    python3 scripts/winter_rewrite.py --apply
step "strip self links (daily)"  python3 scripts/strip_self_links.py --apply
# Guarded duplicate merge (7d gate inside the script): only unambiguous winners, max 5
# per run, losers unpublished + 301, log in data/merge_duplicates_log.json.
step "merge duplicates (auto, 7d gate)" python3 scripts/merge_duplicates.py --auto
# After the operator-approved merges (28.12.): rewrite each group's winner once, in place.
step "consolidate rewrite (one-off)" python3 scripts/consolidate_rewrite.py --apply
# One-off (28.12.): German translations of 4 articles re-targeted to German buying keywords.
step "retarget translations (one-off)" python3 scripts/retarget_translations.py --apply
# AI-content label on articles published before 2026-11-25 (25 per run, idempotent).
step "ai disclosure retrofit (daily)" python3 scripts/ai_disclosure_retrofit.py --apply
# One-line delivery notice (DE/AT/CH/NL only) on the translations for countries we do not serve.
step "delivery notice retrofit (daily)" python3 scripts/delivery_notice_retrofit.py --apply
step "ai act watch (7d gate)"     python3 scripts/ai_act_watch.py
step "reddit worklist (daily)"     python3 scripts/reddit_daily.py
# Replies to the weekly Seeding-Ziele mail (skip/done/später/reset <domain>) -> data/seeding_feedback.json
step "seeding feedback (mail replies)" python3 scripts/seeding_feedback.py
step "seeding targets (7d gate)"   python3 scripts/seeding_targets.py
step "meta ads weekly report"      python3 scripts/meta_ads_report.py
step "seo sales report (monatlich)" python3 scripts/seo_sales_report.py --gated
step "api cost watchdog"           python3 scripts/api_cost_monitor.py
step "dashboard"                   python3 dashboard.py

# NOTE: the Instagram reel is posted 3×/day on its OWN schedule via run_reel.sh
# (morning/noon/evening cron), decoupled from this once-daily SEO pipeline.

# 28-day blog review + site SEO/GEO audit. Self-gates to every 28 days, so a
# daily invocation is harmless (exits early when not due). Ensure Chromium for
# the Playwright vision-UI step (idempotent; quick no-op once installed).
python3 -c "import playwright" 2>/dev/null && playwright install --with-deps chromium >/dev/null 2>&1 || true
step "blog review (28d gate)"      python3 blog_review.py

# ── Persistence: always commit + push; never abort the run ──────────────────
git config user.name  "vps-bot"
git config user.email "leopold@velluto-brand.com"
git add -A

# ── SAFETY NET: never let a secret reach the public repo (see .env.save leak) ─
# Layer 1: drop secret/backup files from the staged set even if .gitignore misses one.
BAD_FILES=$(git diff --cached --name-only \
  | grep -iE '(^|/)\.env([._]|$)|\.(save|bak|orig|swp|swo|pem|key|p12)$|(^|/)id_rsa|(^|/)(credentials|service_account|gdrive_sa|token).*\.json|_sa\.json$' || true)
if [ -n "$BAD_FILES" ]; then
  log "⚠️ SECURITY: unstaging secret-like file(s): $(echo "$BAD_FILES" | tr '\n' ' ')"
  echo "$BAD_FILES" | xargs -r git reset -q HEAD --
  echo "$BAD_FILES" | xargs -r rm -f
fi
# Layer 2: scan staged CONTENT for secret tokens; if found, ABORT commit+push.
SECRET_BLOCK=false
if git diff --cached 2>/dev/null | grep -qE 'sk-ant-[A-Za-z0-9_-]{16}|sk-[A-Za-z0-9]{20}|ghp_[A-Za-z0-9]{20}|github_pat_[A-Za-z0-9_]{20}|AIza[A-Za-z0-9_-]{30}|xox[baprs]-[A-Za-z0-9-]{10}|GOCSPX-[A-Za-z0-9_-]{20}|1//[A-Za-z0-9_-]{30}|ya29\.[A-Za-z0-9_-]{30}|EAA[A-Za-z0-9]{40}|hf[-_][A-Za-z0-9-]{20}|-----BEGIN[A-Z ]*PRIVATE KEY-----'; then
  log "✗ SECURITY: secret-looking token in staged content — commit & push SKIPPED. Inspect 'git diff --cached'."
  SECRET_BLOCK=true
  FAILED+=("SECURITY: secret token blocked from push")
fi

if [ "$SECRET_BLOCK" = true ]; then
  : # leave changes uncommitted; the daily report flags this as ACTION NEEDED
elif git diff --cached --quiet; then
  log "nothing to commit"
else
  git commit -m "chore: daily update $(date -u +%Y-%m-%d)" && log "committed daily update"
fi

# Push with a few retries; tolerate failure so the run still ends cleanly.
PUSH_OK=true
if [ "$SECRET_BLOCK" = true ]; then
  PUSH_OK=false
else
  for i in 1 2 3; do
    if git push origin main; then log "✓ pushed to origin/main"; break; fi
    if [ "$i" = 3 ]; then
      log "✗ git push still failing after 3 tries — commits remain local (check auth)"; PUSH_OK=false
    else
      log "push attempt $i failed; retrying in $((i * 5))s"; sleep $((i * 5))
    fi
  done
fi

# ── Resource watchdog: warn early (email) if a key/quota needs topping up/renewing.
# Silent when everything is healthy; throttled so it won't spam the same warning daily.
log "▶ resource monitor"
python3 resource_monitor.py || log "✗ resource monitor failed"

# ── Daily email report (always) — summary + ⚠️ alert if anything needs action ─
export RUN_FAILED=$(printf '%s\n' "${FAILED[@]}")
export RUN_PUSH_OK="$PUSH_OK"
log "▶ daily email report"
python3 daily_report.py || log "✗ daily report failed"

log "[SEO Bot] Done"
