-- 0001: jobs, memberships, measurements, immutable revisions, previews,
-- Postgres-backed rebuild queue, content-addressed artifacts, audit events.

CREATE TABLE users (
  id          text PRIMARY KEY,
  display_name text NOT NULL,
  token_sha256 text NOT NULL UNIQUE
);

CREATE TABLE jobs (
  id                  uuid PRIMARY KEY,
  shop_id             text NOT NULL,
  site_id             text NOT NULL,
  asset_label         text NOT NULL,
  display_units       text NOT NULL DEFAULT 'mm' CHECK (display_units IN ('mm', 'in')),
  datum               jsonb NOT NULL,
  current_revision_id uuid,
  created_at          timestamptz NOT NULL DEFAULT now()
);

-- roles: view, capture, draft, release (field capture, drafting and release are separate)
CREATE TABLE job_members (
  job_id  uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  user_id text NOT NULL REFERENCES users(id),
  roles   text[] NOT NULL CHECK (roles <@ ARRAY['view','capture','draft','release']::text[]),
  PRIMARY KEY (job_id, user_id)
);
CREATE INDEX job_members_user ON job_members(user_id);

CREATE TABLE measurements (
  id                  text NOT NULL,
  job_id              uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  label               text NOT NULL,
  entered_text        text NOT NULL,
  entered_unit        text NOT NULL,
  normalized_mm       double precision NOT NULL,
  tolerance_mm        double precision,
  source_type         text NOT NULL CHECK (source_type IN ('manual_caliper','manual_tape','scan_estimate','approved_drawing')),
  verification_status text NOT NULL CHECK (verification_status IN ('unverified','verified','rejected')),
  evidence            jsonb NOT NULL DEFAULT '[]',
  author              text NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id, id)
);

CREATE TABLE artifacts (
  job_id     uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  sha256     text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  kind       text NOT NULL,
  object_key text NOT NULL,
  bytes      bigint NOT NULL,
  media_type text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id, sha256)
);

CREATE TABLE revisions (
  id                uuid PRIMARY KEY,
  job_id            uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  number            integer NOT NULL CHECK (number >= 1),
  parent_id         uuid REFERENCES revisions(id),
  state             text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft','reviewed','released','superseded')),
  part_definition   jsonb NOT NULL,
  measurement_ids   text[] NOT NULL DEFAULT '{}',
  recipe_version    text,
  build_status      text NOT NULL CHECK (build_status IN ('succeeded')),
  build_result      jsonb NOT NULL,
  artifact_manifest jsonb NOT NULL,
  change_set        jsonb NOT NULL,
  preview_id        uuid,
  created_by        text NOT NULL REFERENCES users(id),
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, number)
);
ALTER TABLE jobs ADD CONSTRAINT jobs_current_revision_fk FOREIGN KEY (current_revision_id) REFERENCES revisions(id) DEFERRABLE INITIALLY DEFERRED;

-- Applied revisions are immutable. Only the drawing state may advance.
CREATE FUNCTION revisions_immutable() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'revisions are immutable'; END IF;
  IF (NEW.id, NEW.job_id, NEW.number, NEW.parent_id, NEW.part_definition, NEW.measurement_ids, NEW.recipe_version,
      NEW.build_status, NEW.build_result, NEW.artifact_manifest, NEW.change_set, NEW.preview_id, NEW.created_by, NEW.created_at)
     IS DISTINCT FROM
     (OLD.id, OLD.job_id, OLD.number, OLD.parent_id, OLD.part_definition, OLD.measurement_ids, OLD.recipe_version,
      OLD.build_status, OLD.build_result, OLD.artifact_manifest, OLD.change_set, OLD.preview_id, OLD.created_by, OLD.created_at) THEN
    RAISE EXCEPTION 'revisions are immutable';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER revisions_immutable BEFORE UPDATE OR DELETE ON revisions FOR EACH ROW EXECUTE FUNCTION revisions_immutable();

CREATE TABLE previews (
  id                  uuid PRIMARY KEY,
  job_id              uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  base_revision_id    uuid REFERENCES revisions(id),
  kind                text NOT NULL DEFAULT 'edit' CHECK (kind IN ('edit','seed')),
  revision_label      text NOT NULL,
  source              text NOT NULL DEFAULT 'numeric',
  operations          jsonb NOT NULL,
  normalized_inputs   jsonb NOT NULL DEFAULT '[]',
  proposed_definition jsonb,
  dimension_changes   jsonb NOT NULL DEFAULT '[]',
  lock_report         jsonb NOT NULL DEFAULT '[]',
  status              text NOT NULL CHECK (status IN ('rejected','queued','running','succeeded','failed','applied','superseded')),
  errors              jsonb NOT NULL DEFAULT '[]',
  build_result        jsonb,
  artifact_manifest   jsonb,
  applied_revision_id uuid REFERENCES revisions(id),
  created_by          text NOT NULL REFERENCES users(id),
  created_at          timestamptz NOT NULL DEFAULT now(),
  finished_at         timestamptz,
  CHECK (kind = 'seed' OR base_revision_id IS NOT NULL)
);
CREATE INDEX previews_job ON previews(job_id, created_at);

CREATE TABLE build_queue (
  id          bigserial PRIMARY KEY,
  preview_id  uuid NOT NULL UNIQUE REFERENCES previews(id) ON DELETE CASCADE,
  status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done')),
  attempts    integer NOT NULL DEFAULT 0,
  enqueued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  started_at  timestamptz,
  finished_at timestamptz,
  worker      text
);
CREATE INDEX build_queue_pending ON build_queue(id) WHERE status = 'queued';

CREATE TABLE events (
  id         bigserial PRIMARY KEY,
  job_id     uuid REFERENCES jobs(id) ON DELETE CASCADE,
  actor      text,
  kind       text NOT NULL,
  detail     jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
