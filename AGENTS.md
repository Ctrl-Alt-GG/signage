# AGENTS.md: Ctrl-Alt-GG Signage

> Canonical guide for AI coding agents (GitHub Copilot, Cursor, Codex, Claude
> and friends) and for humans working on this repository. Read this first.
> The code is the source of truth for everything this file does not state:
> there is no docs folder, and generated files are never committed.

## 1. What this repo is

The digital signage for the Ctrl-Alt-GG LAN party: bilingual (Hungarian
first, English second) slides on the organizers' background artwork, mixed
with live data from the other Ctrl-Alt-GG systems (schedule, game servers,
tournament, streams), steered from a Django admin during the event. It runs
on the venue network only.

Two application images, plus Postgres:

| Component | Image | Runs |
|---|---|---|
| backend | `docker/backend.Dockerfile`: Python on Debian slim | Django admin (the only management UI), the JSON API, the upstream integrations, the YAML content import |
| frontend | `docker/frontend.Dockerfile`: rootless nginx on Debian | The React 19 + TypeScript + Tailwind CSS v4 display built by Vite and Django's collected static files. nginx also proxies `/api/`, `/admin/` and `/health/` to the backend, so a kiosk or an organizer sees one origin |

Each image contains only what its component needs to run. No alpine
variants anywhere.

## 2. Where things live

| Fact | Lives in |
|---|---|
| Event facts, Wi-Fi, links, organizers, phases | `content/event.yaml` |
| Slide copy | `content/slides.yaml` |
| Schedule rows | `content/schedule.yaml` |
| Games, colours, Projectile aliases | `content/games.yaml` |
| Announcement templates | `content/announcements.yaml` |
| Data model and admin | `src/signage/models.py`, `src/signage/admin.py` |
| YAML import and the prose lint rules | `src/signage/content/` |
| What a screen shows: passes, phases, schedule view | `src/signage/rendering/` |
| The JSON API and its serializers (the frontend contract) | `src/signage/api/` |
| Upstream systems: Projectile, Bracket, Streams | `src/signage/integrations/` |
| Settings, file storage wiring, gunicorn | `src/config/` |
| Stage geometry and the content-safe area | `frontend/src/lib/stage.ts` |
| Layouts, bilingual rendering, design tokens | `frontend/src/layouts/`, `frontend/src/lib/i18n.tsx`, `frontend/src/app.css` |
| Container images and the nginx configuration | `docker/` |
| Stacks and their variables | `compose.yaml`, `compose.local.yaml`, `.env.example` |
| Pipeline | `.github/workflows/pipeline.yml` |
| The background artwork | `assets/background.svg` (never edited) |
| Tool versions | `pyproject.toml`, `uv.lock`, `.python-version`, `frontend/package.json`, `frontend/.nvmrc`, `docker/*.Dockerfile` |

Do not repeat versions or URLs in prose; link to the file that pins them.

## 3. Settled decisions

- Backend: the latest Django. Django plugins and Python libraries first;
  custom code only when neither suffices. What is in use and why is
  visible in `pyproject.toml` and the settings.
- Frontend: the latest React and Tailwind CSS v4. React plugins and
  TypeScript libraries first, without unnecessary UI kits or carousel wrappers.
  Utilities, not custom CSS; one stylesheet, `frontend/src/app.css`, holds the
  tokens. Rotation mounts only the active slide so hidden live slides do not
  poll thumbnails in the background.
- Only the backend talks to other systems. The frontend talks only to the
  backend API. Upstream REST endpoints and credentials are configured in
  the admin (Integration rows); systems without an API are fed through
  the admin by hand.
- Organizers manage everything in the Django admin. Slides, schedule,
  games and event facts load from `content/*.yaml` (`loadcontent` or the
  admin import). Rows are matched by a stable key (slide id, schedule
  `key`, game slug, phase key, template key); a row saved in the admin,
  the event included, carries `origin=admin` and later imports skip it
  unless overwrite is requested, so a redeploy never undoes an organizer's
  edit. The background SVG is exchangeable in the admin.
- Concurrent edits never overwrite each other silently. Versioned models
  carry `django-concurrency`'s `AutoIncVersionField`. An import locks the
  rows it checks for `origin=admin` before it writes them. Admin change forms
  and editable lists verify a signed revision token
  (`src/signage/concurrency.py`); when a row changed meanwhile, saving is
  refused while keeping the organizer's typed inputs visible to copy.
- Admin logins are protected by `django-axes` per-username lockout behind
  nginx's IP rate limit. Uploaded background SVGs are capped at 2 MB and
  parsed with `defusedxml`, rejecting DTDs, entities, scripts, event handlers
  and external URLs.
- Production caching uses `diskcache_community.DjangoCache` on the persistent
  `cache` volume (`CACHE_DIR=/app/data/cache`). It provides atomic `cache.add()`
  refresh locks across gunicorn workers and preserves last-good upstream
  snapshots across restarts. `signage.cache.SignageDisk` extends `SafeJSONDisk`
  to store timestamps and thumbnails in JSON and reject pickled entries.
- Content YAML validation uses Pydantic v2 schemas in
  `src/signage/content/lint.py`, shared by `scripts/render_content.py`,
  `manage.py loadcontent` and admin YAML imports.
- The OpenAPI schema is served to staff at `/api/schema/` via
  `drf-spectacular` (no Swagger sidecar assets in the frontend image).
- The database keeps the invariants that forms and the import check:
  date windows, ranges and the stage geometry are check constraints
  (`signage/migrations/0006_database_checks.py`), so a script or a bulk
  update cannot store what no screen can show.
- A slide's source decides its live data and the layouts that can draw it.
  `LAYOUT_SOURCES` in `src/signage/content/lint.py` is the one table of
  them: the import, the admin and the API schema follow it. A bundle's
  passes are a union keyed by `source`, so the display's types for live
  data come from the schema, never written by hand.
- Files: nginx serves Django's static files, collected while building the
  frontend image. Uploaded backgrounds live on the backend's persistent
  `media` volume and are served only through the sandboxed background API.
  MinIO was removed because the community server is unmaintained and the
  application only needs a few local files. The backend never serves static
  files in production. Back up the media volume with the database.
- Access rights are fixed: the API is read-only and anonymous, the admin and
  slide previews (`?preview=`, `?phase=`) are always staff-only (including
  when `DEBUG=True`). Upstream errors name internal addresses, so they appear
  in the admin overview and never in the API. Upstream URLs block loopback,
  link-local and unspecified addresses while allowing LAN and Docker hosts;
  public thumbnail fetches never forward upstream credentials.
- An upstream operation has one deadline for all of its requests, and an
  answer has a size limit (`SIGNAGE_UPSTREAM_MAX_BYTES`,
  `SIGNAGE_THUMBNAIL_MAX_BYTES`). One request at a time builds the shared
  bundle of a screen or fetches a thumbnail; the others get the previous
  one, or wait for the first when there is none.
- An answer from Streams counts as an observation only when Streams says
  it could see its media server. While it can't, the channels it last
  confirmed stay on screen, marked as not current, until that observation
  is `SIGNAGE_STREAMS_RETAIN_SECONDS` old.
- The admin runs on `signage.sites.SignageAdminSite`; its own pages, such
  as the overview, are URLs of that site. Django's CSP middleware serves
  the admin and the API without inline script or style: admin styles go in
  `src/signage/static/signage/admin.css`.
- Generated files are git-ignored and never committed:
  `frontend/openapi.yaml`, `frontend/src/api/schema.d.ts`,
  `frontend/dist/`, `*.tsbuildinfo`, `docs/`, `screenshots/`, `data/`.

## 4. Display invariants

- The stage is 1920x1080 and every piece of text stays inside the
  content-safe area, x 96 to 1824 and y 204 to 768
  (`frontend/src/lib/stage.ts`; overridable in Display settings).
- Every slide is bilingual on one pass: Hungarian large, English beneath
  at 0.72em; one-line labels join the two with a middle dot. Hungarian is
  required, English falls back to Hungarian.
- Live slides fall back to last-good data, then to their `empty` text.
  A Streams slide that has neither says that the live streams can't be
  listed, rather than that none is live. The room never sees an error: a
  screen turned off in the admin answers 410 and shows only the
  background. An unknown screen says so.
- A request for the bundle gives up after 30 seconds, so the screen keeps
  asking. Live slides leave the rotation five minutes after the screen
  should have had a newer answer, whether its requests failed or still
  wait; the countdown stays until 15 minutes after `starts_at` (showing
  "We are live!" during the grace window) and then leaves the rotation.
- Live layouts fit the content-safe area with full lists in both
  languages: eight server cards, up to four stream tiles (adaptive 1/2/3/4
  column grid), two live matches (with live scores) plus four upcoming and
  three results (highlighting winners), six schedule rows.
- A now/next column shows two entries, or one and the count of the
  others, with `later` covering all remaining schedule slots.
- The Wi-Fi layout reads exact structured credentials, preserving spaces
  inside high-contrast dark inset boxes with a security badge (no literal
  surrounding quotation marks). Open networks show no password.
- List slides omit individual items whose `{placeholder}` is unresolved
  (such as `assembly_point` on `safety`) with a warning rather than dropping
  the entire slide; a slide is dropped only if a required slide field or all
  of its items are unresolved.
- Live tournament matches appear in consecutive passes, two per page,
  with the displayed range and total shown. Each page keeps the slide's
  configured duration, so all matches appear during one rotation.
- Announcement severity takes precedence over bar/takeover mode. Only
  the highest active severity is shown; peers use a takeover if present,
  otherwise their bars rotate. Lower levels resume when it ends.
- Nothing is fetched from the public internet by the display: fonts,
  icons and QR codes are bundled or generated.
- Tailwind v4 syntax only (`@import "tailwindcss"`, `@theme`, `@source`).

## 5. How to work

- Content changes go through the YAML files;
  `python3 scripts/render_content.py --check` lints them (both languages
  present, bullet limits, banned typography). Without `--check` it also
  writes a Markdown preview to the git-ignored `docs/content.md`.
  Content YAML uses plain mappings and lists. Aliases and merge keys are
  rejected before expansion; imports also limit nesting and node counts.
- Keep the copy honest to its sources (the homepage and Care). Anything
  only an organizer knows stays `CHANGE-ME` in the seed and is set in the
  admin; the app drops a slide with an unresolved value.
- API changes: edit the serializers, regenerate the schema and the
  TypeScript types (section 7), then adjust the frontend. A new layout or
  source goes into `LAYOUT_SOURCES`, the `Slide` choices and, for live
  data, `LIVE_SERIALIZERS` in `src/signage/api/serializers.py`; a test
  checks that they agree and that real bundles match the schema.
- No new framework, bundler, queue or storage service without a line in
  section 3 saying why.
- `.github/workflows/**` changes only when the workflow is the subject of
  the change.

## 6. Conventions

- Python 3.14, Django 6, `uv`, `ruff` (line length 100, rules
  `E F I N UP B SIM DJ RUF`), `src/` layout, settings split
  `base/development/production`, mirrored from `Ctrl-Alt-GG/streams`.
- Frontend: React 19, TypeScript, Vite, Tailwind CSS v4 (`@tailwindcss/vite`),
  TanStack Query for the API, openapi-fetch with types generated from the
  backend schema, and a curated static `lucide-react` icon map.
- Bilingual content is data: `_hu` and `_en` columns, Hungarian required.
- Hungarian is written natively, informal "te", second person, present
  tense. English is idiomatically independent, not a calque.
- Prose rules from the homepage apply to copy, comments and commit
  messages: no em dashes, no en dashes, no ellipsis character, no curly
  quotes, no non-breaking spaces, no emoji in text, no filler
  superlatives. Hyphen for ranges (`10-15 perc`), three periods for an
  ellipsis, straight quotes.
- Comments state what the code cannot. No narration of the next line.
- Commit messages: imperative subject under 72 characters, a body that
  says why. No model names or tool advertisements in commits.

### Content quality

Write for each artifact's audience. Product text helps people use the
application; comments explain non-obvious behaviour; tests describe behaviour;
change descriptions explain the change and relevant validation.

Include only information needed for the artifact's purpose. Keep commissioning
conversations, incidental personal context, and task-execution narration out of
delivered content, including metadata. State durable requirements directly and
explain relevant product or technical rationale. Preserve useful technical
provenance and required attribution. Instructional and example material belongs
only where the artifact's purpose requires it.

Before handing off, review all changed content in context, including new files
and less visible text. Each statement should be useful to its reader without
access to the development conversation.

Sweep before committing:

```bash
git diff --name-only main \
  | grep -v 'scripts/render_content.py' \
  | xargs -r env LC_ALL=C.UTF-8 grep -HnP '[\x{2013}\x{2014}\x{2026}\x{2018}\x{2019}\x{201C}\x{201D}\x{00A0}]'
```

The sweep must print nothing. `scripts/render_content.py` is excluded
because it lists the banned glyphs in order to reject them. Use a UTF-8
locale: under `LC_ALL=C` a byte-wise bracket match flags accented letters
such as `Ó` and `Ü` by mistake.

## 7. Running the project

```bash
uv sync                                    # Python 3.14 and the backend dependencies
uv run python manage.py migrate
uv run python manage.py loadcontent        # content/*.yaml into the database
uv run python manage.py createsuperuser
uv run python manage.py spectacular --file frontend/openapi.yaml --validate
(cd frontend && pnpm install && pnpm openapi)   # TypeScript types from the schema
uv run python manage.py runserver          # admin and API on :8000
(cd frontend && pnpm dev)                  # the display on :5173, proxying the backend
```

Open <http://localhost:5173/> for the display and
<http://localhost:5173/admin/> for the admin (the Vite proxy forwards it,
like nginx does in production). The display route is
`/display/<screen>/`; the root redirects to the default screen.

The whole stack in containers, built from this checkout:
`docker compose -f compose.local.yaml up --build`, then
<http://localhost:8080/>. The published images run with `compose.yaml`
and a `.env` copied from `.env.example`.

## 8. Checks before a commit

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest                              # Django checks, migrations, content lint, schema validity included
uv run python manage.py spectacular --file frontend/openapi.yaml --validate
(cd frontend && pnpm openapi && pnpm typecheck && pnpm test && pnpm build)
(cd frontend && pnpm preview) &            # :4173, proxies the backend on :8000
uv run python scripts/screenshots.py --username <staff> --password <password>  # safe area, clipping and overflow, with full live data
```

Production runs PostgreSQL. With `DATABASE_URL` set to a PostgreSQL
database whose user may create databases, `uv run pytest` runs on it: the
constraints and the migrations of populated tables as PostgreSQL applies
them, and the tests marked `postgres` that SQLite skips, where an import
and organizers save the same rows at once.

`scripts/smoke.py` checks the two images served together: routing on one
origin, the headers of each part, and signing in to the admin through
nginx.

```bash
docker compose -f compose.local.yaml up --build --detach --wait
docker compose -f compose.local.yaml exec -T -e DJANGO_SUPERUSER_PASSWORD=<password> \
  web python manage.py createsuperuser --noinput --username smoke --email smoke@example.invalid
uv run python scripts/smoke.py --username smoke --password <password>
docker compose -f compose.local.yaml down --volumes
```

The pipeline runs all of these, then builds the two images and, on
`main` and `v*` tags, publishes them to GHCR.

## 9. Do-not-touch list

- `assets/background.svg`: the organizers' artwork, stored verbatim.
- Generated files are regenerated, never edited or committed: the OpenAPI
  schema, `frontend/src/api/schema.d.ts`, `frontend/dist/`,
  `screenshots/`, `docs/`.
- `.github/workflows/**` unless the workflow is the subject of the change.
- Content of `LICENSE` (GPL-3.0).

## 10. Definition of done

A change is done when the checks in section 8 pass, the screenshot script
passes for anything that touches layouts or styles, and this file reflects
any changed behaviour or convention. "It renders on my machine" is not
done; the screenshot script and the test suite are.

## 11. Where the other agent files fit

- `.github/copilot-instructions.md`: thin always-loaded pointer to this
  document with the invariants Copilot Chat must never break.
- `.github/PULL_REQUEST_TEMPLATE.md`: the PR checklist.
