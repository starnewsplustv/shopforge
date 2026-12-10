-- 0002: versioned bend recipes, revision reviews, releases (shop packets),
-- release builds on the same queue, synthetic-job flag, revision state machine.

ALTER TABLE jobs ADD COLUMN is_synthetic boolean NOT NULL DEFAULT false;

CREATE TABLE bend_recipes (
  id         text NOT NULL,
  version    integer NOT NULL CHECK (version >= 1),
  status     text NOT NULL CHECK (status IN ('synthetic','proposed','approved','retired')),
  body       jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, version)
);
CREATE FUNCTION bend_recipes_immutable() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' OR NEW.body IS DISTINCT FROM OLD.body OR NEW.id IS DISTINCT FROM OLD.id OR NEW.version IS DISTINCT FROM OLD.version THEN
    RAISE EXCEPTION 'bend recipes are immutable; add a new version';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER bend_recipes_immutable BEFORE UPDATE OR DELETE ON bend_recipes FOR EACH ROW EXECUTE FUNCTION bend_recipes_immutable();

-- Drawing state may only move forward: draft -> reviewed -> released -> superseded (reviewed -> superseded too).
CREATE FUNCTION revisions_state_forward() RETURNS trigger AS $$
BEGIN
  IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
       (OLD.state = 'draft' AND NEW.state = 'reviewed') OR
       (OLD.state = 'reviewed' AND NEW.state IN ('released','superseded')) OR
       (OLD.state = 'released' AND NEW.state = 'superseded')) THEN
    RAISE EXCEPTION 'revision state % -> % is not allowed', OLD.state, NEW.state;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER revisions_state_forward BEFORE UPDATE ON revisions FOR EACH ROW EXECUTE FUNCTION revisions_state_forward();

CREATE TABLE revision_reviews (
  id          uuid PRIMARY KEY,
  job_id      uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  revision_id uuid NOT NULL UNIQUE REFERENCES revisions(id),
  reviewer    text NOT NULL REFERENCES users(id),
  binding     jsonb NOT NULL,   -- exact revision, definition hash, measurement snapshot, recipe version, artifact hashes
  notes       text NOT NULL DEFAULT '',
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE releases (
  id              uuid PRIMARY KEY,
  job_id          uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  revision_id     uuid NOT NULL REFERENCES revisions(id),
  review_id       uuid NOT NULL REFERENCES revision_reviews(id),
  request_key     text NOT NULL,
  status          text NOT NULL CHECK (status IN ('queued','building','published','failed')),
  attempts        integer NOT NULL DEFAULT 0,
  requested_by    text NOT NULL REFERENCES users(id),
  errors          jsonb NOT NULL DEFAULT '[]',
  manifest        jsonb,
  manifest_sha256 text,
  superseded_by   uuid REFERENCES releases(id),
  created_at      timestamptz NOT NULL DEFAULT now(),
  published_at    timestamptz,
  UNIQUE (job_id, request_key),
  CHECK ((status = 'published') = (manifest IS NOT NULL AND published_at IS NOT NULL))
);
CREATE UNIQUE INDEX releases_one_current ON releases(job_id) WHERE status = 'published' AND superseded_by IS NULL;

ALTER TABLE build_queue ALTER COLUMN preview_id DROP NOT NULL;
ALTER TABLE build_queue ADD COLUMN release_id uuid UNIQUE REFERENCES releases(id) ON DELETE CASCADE;
ALTER TABLE build_queue ADD CONSTRAINT build_queue_one_target CHECK (num_nonnulls(preview_id, release_id) = 1);
