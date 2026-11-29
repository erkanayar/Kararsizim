# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Kararsızım**: a Turkish-language web app where logged-in users open quick polls (2–5 choices) and vote. Django 6.1 + PostgreSQL (Supabase, DB only — no Supabase Auth) + plain HTML/CSS/JS, deployed to Vercel. The full spec (data model rules, URLs, design tokens, phases) lives in [docs/KARARSIZIM_PLAN.md](docs/KARARSIZIM_PLAN.md); read it before changing behaviour. Phase 1 (local prototype) is done; Phase 2 is Supabase + Vercel deployment.

## Commands

Windows/PowerShell; the venv is `.venv` (Python 3.14).

```powershell
.venv\Scripts\python manage.py runserver
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py makemigrations
.venv\Scripts\python manage.py test                                   # all tests (~35s, password hashing dominates)
.venv\Scripts\python manage.py test polls.tests.VoteTests.test_second_vote_is_409   # single test
```

`manage.py test` always uses SQLite (guard in `settings.py`); every other command, including `runserver`, uses `DATABASE_URL` from `.env` when set, i.e. the **real Supabase database**. For local experiments run with `$env:DATABASE_URL=""` (the `.claude/launch.json` preview config already does). No linter is configured. `.env` (gitignored, copy from `.env.example`) is loaded by python-dotenv; with no `DATABASE_URL` the app uses local `db.sqlite3`. With `DJANGO_DEBUG` off, `DJANGO_SECRET_KEY` is required or settings raise.

## Working rules (from the plan)

- Work one phase at a time; present a short plan and get approval before starting a phase; stay inside its scope.
- No new dependencies without stating the reason first (only Django, dj-database-url, psycopg[binary], python-dotenv). Dependencies are listed twice and must stay in sync: `requirements.txt` (local) and `pyproject.toml` (Vercel ignores `requirements.txt` when `pyproject.toml` exists).
- Code, comments and identifiers in English; **all user-facing text in Turkish** (`LANGUAGE_CODE="tr"`, messages via Django `messages`).
- Business rules are enforced server-side; JS is progressive enhancement only.

## Architecture

- **`accounts`**: custom `User(AbstractUser)` with `USERNAME_FIELD = "email"`. Email is stored lowercased (`save()` and the manager both normalize it) and must never appear in templates or JSON. Username uniqueness is case-insensitive via a `Lower("username")` `UniqueConstraint`; the plain `username` column is intentionally not `unique=True`. Login goes through `accounts.backends.EmailBackend` (case-insensitive email lookup); `login()` after registration must pass that backend explicitly.
- **`polls`**: `Poll` → `Choice` (ordered) and `Vote(user | voter_token, poll, choice)`. **Guests can vote** (user's decision, overriding plan §1.1): a guest is identified by a random token in the signed `voter` cookie (`_voter_token()`, `_remember_guest()` in `polls/views.py`), stored in `Vote.voter_token` with `user` NULL. Database constraints: one vote per user per poll, one per guest token per poll (both partial unique constraints) and a CheckConstraint that exactly one of `user`/`voter_token` is set. The vote view relies on the resulting `IntegrityError` → 409 rather than check-then-insert; a logged-in user whose browser already voted as a guest is also blocked (409). Clearing cookies lets a guest vote again — rate limiting is Phase 4. Creating and deleting polls still require login. `Vote.clean()` (called from `save()`) rejects a choice from another poll. Vote counts are never stored; they come from `Count("votes")` annotations.
- **Poll display pipeline** (`polls/views.py`): `_with_choices()` prefetches annotated choices, then `_prepare()` attaches `can_vote`, `show_results`, `choice_rows`, `is_owner`, etc. to each poll. `show_results` is false only for logged-in users who haven't voted, and in that case `_prepare` sets per-choice votes/percent to `None` so numbers never reach the HTML. `templates/polls/_poll_card.html` renders purely from these attributes and is shared by feed and detail.
- **Vote endpoint** (`/anket/<id>/oy/`, open to guests): serves both plain form posts (redirect + message) and `fetch` calls (JSON, detected via `X-Requested-With` or `Accept: application/json`). `static/js/vote.js` builds the results DOM from the JSON response, so its markup/classes must stay in sync with the results block in `_poll_card.html`. Option colour slot is `index % 5 + 1` (`opt-N` classes) in both places.
- **Feed, search, profile, share** (phase 3): `feed` filters with `?q=` on `question` only (`icontains`, capped at 100 chars) and `_pager.html` carries `q` across pages. `/@<username>/` (`user_polls`) looks the user up case-insensitively and redirects to the canonical casing; both pages go through `_paginate()` → `_prepare()`, so result-hiding rules apply everywhere. The poll detail page emits Open Graph tags (title, choice texts) — never vote counts or e-mail. `static/js/share.js` reveals the (HTML-`hidden`) copy-link button; it builds the URL from `data-share-path`.
- **Feed tabs and expiry**: `feed` reads `?sekme=` (`yeni` default, `populer` = ordered by `Count("votes")` then newest, `kapananlar` = closed polls, most recently closed first, `oy-vermediklerim` = login-only, excludes polls the user voted on and closed ones; a guest is redirected to login). `_feed_url()` builds the tab/search query string used by tab links, the pager (`extra_query`) and the search form. `Poll.ends_at` (nullable) closes voting; `Poll.is_closed` is checked in the `vote` view (403 + `closed: true` in JSON) and `_prepare()` treats a closed poll as result-visible for everyone (`poll.closed`, `can_vote`). Durations live in `polls/forms.py` (`DURATIONS`). Migrations `0002_poll_ends_at` and `0003_guest_votes` have not been applied to Supabase yet: run `manage.py migrate` with `DATABASE_URL` set before deploying (no new tables, so RLS stays as is).
- **Poll creation**: `PollForm` is a plain `Form`; choices arrive as repeated `choices` inputs and are validated in `clean()` (2–5, trimmed, case-insensitive duplicates, ≤100 chars). `static/js/create-poll.js` only adds/removes inputs.
- **Settings** (`config/settings.py`): DB config uses `dj_database_url` with `DISABLE_SERVER_SIDE_CURSORS` and `conn_max_age=0` for Supabase's transaction pooler (port 6543). Secure cookies / proxy SSL header apply only when `DEBUG` is off.
- **Design**: the user replaced plan §6 (lilac/pink, pastel) with a cleaner look modelled on a reference screenshot: light grey background, flat header, segmented-pill tabs, 2-column grid of compact cards (`poll-grid`), indigo primary, Inter font, monospace vote count, red "Kapalı". Tokens are CSS variables in `static/css/main.css`; no CSS framework. `_poll_card.html` has two modes via `compact`: feed/profile cards are compact and fully clickable (stacked colour bar + verdict, or small option chips when the viewer may still vote), the detail page uses `is-full` (option buttons / full result rows). The verdict ("Karar net" / "Az farkla önde" / "Kalabalık da kararsız" / "Henüz oy yok") is computed by `_verdict()` from the distribution, so it is only set when results are visible; `vote.js` mirrors both result layouts and reads `verdict` from the vote JSON.
