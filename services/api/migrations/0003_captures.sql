-- 0003: field capture sessions from the phone app (milestone 3).
-- A capture is created from its manifest, its blobs arrive one by one (each
-- upload idempotent on blob_id + sha256), and finalize turns its
-- measurements into unverified job measurements exactly once.

CREATE TABLE captures (
  id              uuid PRIMARY KEY,
  job_id          uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  manifest        jsonb NOT NULL,
  manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
  status          text NOT NULL CHECK (status IN ('receiving', 'finalized')),
  created_by      text NOT NULL REFERENCES users(id),
  created_at      timestamptz NOT NULL DEFAULT now(),
  finalized_at    timestamptz,
  -- delivery counters: how often the phone retried each step (diagnostics and acceptance evidence)
  create_requests   integer NOT NULL DEFAULT 1,
  finalize_requests integer NOT NULL DEFAULT 0
);
CREATE INDEX captures_job ON captures (job_id, created_at);

CREATE TABLE capture_blobs (
  capture_id   uuid NOT NULL REFERENCES captures(id) ON DELETE CASCADE,
  blob_id      text NOT NULL,
  sha256       text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  bytes        bigint NOT NULL CHECK (bytes > 0),
  media_type   text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('photo', 'audio', 'depth', 'mesh')),
  received_at  timestamptz,
  put_requests integer NOT NULL DEFAULT 0,   -- every PUT, including retries
  stored_count integer NOT NULL DEFAULT 0 CHECK (stored_count <= 1),  -- times bytes were accepted: 0 or 1
  PRIMARY KEY (capture_id, blob_id)
);

ALTER TABLE measurements
  ADD COLUMN capture_id     uuid REFERENCES captures(id),
  ADD COLUMN anchor         jsonb,
  ADD COLUMN mark_ids       text[] NOT NULL DEFAULT '{}',
  ADD COLUMN tolerance_text text,
  ADD COLUMN verified_by    text REFERENCES users(id),
  ADD COLUMN verified_at    timestamptz,
  ADD COLUMN verification_note text;
