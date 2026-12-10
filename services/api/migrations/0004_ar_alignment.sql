-- 0004: AR return visits (milestone 4).
-- A job marker defines the job origin on the machine: T_marker_from_job (mm, column-major 4x4).
-- Reference points are measured independently and are never used to align; they only test the overlay.
-- Redefining a marker makes a new version; checks record which version they used.

CREATE TABLE job_markers (
  job_id           uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  marker_id        text NOT NULL,
  version          integer NOT NULL CHECK (version >= 1),
  marker_type      text NOT NULL CHECK (marker_type IN ('apriltag_36h11', 'arcore_augmented_image')),
  size_mm          double precision NOT NULL CHECK (size_mm > 0),
  marker_from_job  double precision[] NOT NULL CHECK (array_length(marker_from_job, 1) = 16),
  placement_note   text NOT NULL DEFAULT '',
  reference_points jsonb NOT NULL,
  residual_threshold_mm double precision NOT NULL DEFAULT 10 CHECK (residual_threshold_mm > 0),
  created_by       text NOT NULL REFERENCES users(id),
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id, marker_id, version)
);

CREATE TABLE alignment_checks (
  id              uuid PRIMARY KEY,
  job_id          uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  revision_id     uuid NOT NULL REFERENCES revisions(id),
  marker_id       text NOT NULL,
  marker_version  integer NOT NULL,
  device_id       text NOT NULL,
  device_model    text NOT NULL,
  user_id         text NOT NULL REFERENCES users(id),
  mode            text NOT NULL CHECK (mode IN ('marker', 'manual')),
  tracking        text NOT NULL CHECK (tracking IN ('NORMAL', 'LIMITED', 'NONE')),
  sightings       integer NOT NULL CHECK (sightings >= 0),
  drift_mm        double precision NOT NULL,
  drift_deg       double precision NOT NULL,
  residuals       jsonb NOT NULL,
  status          text NOT NULL CHECK (status IN ('VERIFIED', 'UNVERIFIED', 'MANUAL')),
  reasons         jsonb NOT NULL,
  time_to_acquire_ms double precision,
  observed_at     timestamptz NOT NULL,
  received_at     timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (job_id, marker_id, marker_version) REFERENCES job_markers (job_id, marker_id, version)
);
CREATE INDEX alignment_checks_job ON alignment_checks (job_id, observed_at);
