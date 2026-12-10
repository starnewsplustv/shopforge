# Migrations

Plain SQL in `services/api/migrations/`, applied in filename order by `python -m shopforge_api.migrate` and recorded in `schema_migrations`. `--reset` drops the schema (dev/test only).

| File | Change |
|---|---|
| `0002_recipes_reviews_releases.sql` | bend_recipes (immutable), revision state machine trigger, revision_reviews (binding), releases (request_key unique per job, one current release per job), build_queue can carry a release, jobs.is_synthetic |
| `0001_init.sql` | users, jobs, job_members (roles view/capture/draft/release), measurements, artifacts (content hashes), revisions (immutable via trigger, unique number per job), previews, build_queue, events |

Rules: never edit an applied migration; add a new file. Revisions cannot be updated or deleted except for `state` (draft → reviewed → released → superseded, used from milestone 2).
