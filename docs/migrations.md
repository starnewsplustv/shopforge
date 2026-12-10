# Migrations

Plain SQL in `services/api/migrations/`, applied in filename order by `python -m shopforge_api.migrate` and recorded in `schema_migrations`. `--reset` drops the schema (dev/test only).

| File | Change |
|---|---|
| `0006_pilot.sql` | pilot_authorizations (scopes capture/release/external_model, revocable), measurements.entry_method/entry_seconds/entry_edits/heard_text, release_checks (drawing, cut import, first article), fit_corrections |
| `0005_prompt_requests.sql` | prompt_requests (command text, proposal, provider, base revision) |
| `0004_ar_alignment.sql` | job_markers (versioned), alignment_checks (server-derived status) |
| `0003_captures.sql` | captures, capture_blobs (idempotent per blob), measurement evidence and verification columns |
| `0002_recipes_reviews_releases.sql` | bend_recipes (immutable), revision state machine trigger, revision_reviews (binding), releases (request_key unique per job, one current release per job), build_queue can carry a release, jobs.is_synthetic |
| `0001_init.sql` | users, jobs, job_members (roles view/capture/draft/release), measurements, artifacts (content hashes), revisions (immutable via trigger, unique number per job), previews, build_queue, events |

Rules: never edit an applied migration; add a new file. Revisions cannot be updated or deleted except for `state` (draft → reviewed → released → superseded, used from milestone 2).
