-- 0006: Lawless pilot prep (milestone 6).
-- * pilot_authorizations: a real (non-synthetic) job accepts field captures, releases or
--   external-model prompts only while an unrevoked authorization covers that scope.
-- * measurements.entry_*: how each value was entered on the phone (typed vs voice-assisted).
-- * release_checks: shop lead's drawing check, cutting-software import check, first article.
-- * fit_corrections: what had to change at install, per release (including "none").

CREATE TABLE pilot_authorizations (
  id                 uuid PRIMARY KEY,
  job_id             uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  authorized_by_name text NOT NULL CHECK (length(authorized_by_name) BETWEEN 1 AND 200),
  document_ref       text NOT NULL CHECK (length(document_ref) BETWEEN 1 AND 500),
  scopes             text[] NOT NULL CHECK (cardinality(scopes) > 0 AND scopes <@ ARRAY['capture', 'release', 'external_model']::text[]),
  expires_on         date,
  recorded_by        text NOT NULL REFERENCES users(id),
  created_at         timestamptz NOT NULL DEFAULT now(),
  revoked_at         timestamptz,
  revoked_by         text REFERENCES users(id)
);
CREATE INDEX pilot_authorizations_job ON pilot_authorizations (job_id);

ALTER TABLE measurements
  ADD COLUMN entry_method  text CHECK (entry_method IN ('typed', 'voice_assisted')),
  ADD COLUMN entry_seconds double precision CHECK (entry_seconds >= 0),
  ADD COLUMN entry_edits   integer CHECK (entry_edits >= 0),
  ADD COLUMN heard_text    text;

CREATE TABLE release_checks (
  id          uuid PRIMARY KEY,
  job_id      uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  release_id  uuid NOT NULL REFERENCES releases(id),
  kind        text NOT NULL CHECK (kind IN ('drawing_verified', 'cut_import', 'first_article')),
  result      text NOT NULL CHECK (result IN ('pass', 'fail')),
  tool        text,               -- e.g. the waterjet's CAM software and version
  measured    jsonb NOT NULL DEFAULT '[]',   -- [{label, expected_mm, measured_mm}]
  notes       text,
  checked_by  text NOT NULL REFERENCES users(id),
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX release_checks_release ON release_checks (release_id);

CREATE TABLE fit_corrections (
  id          uuid PRIMARY KEY,
  job_id      uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  release_id  uuid NOT NULL REFERENCES releases(id),
  feature_id  text,
  action      text NOT NULL CHECK (action IN ('none', 'shim', 'redrill', 'slot', 'trim', 'rebend', 'remake', 'other')),
  delta_mm    double precision,
  notes       text,
  reported_by text NOT NULL REFERENCES users(id),
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (action <> 'none' OR (feature_id IS NULL AND delta_mm IS NULL))
);
CREATE INDEX fit_corrections_job ON fit_corrections (job_id);
