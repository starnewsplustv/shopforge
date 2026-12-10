-- 0005: prompt requests (milestone 5). The text is job data, kept with the job; routine logs and
-- events record only the provider, status and operation names.
CREATE TABLE prompt_requests (
  id               uuid PRIMARY KEY,
  job_id           uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  base_revision_id uuid NOT NULL REFERENCES revisions(id),
  user_id          text NOT NULL REFERENCES users(id),
  text             text NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
  selected_feature text,
  provider         text NOT NULL,
  proposal         jsonb NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX prompt_requests_job ON prompt_requests (job_id, created_at);
