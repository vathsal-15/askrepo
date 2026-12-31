CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS repos (
  id SERIAL PRIMARY KEY,
  owner TEXT NOT NULL,
  name TEXT NOT NULL,
  url TEXT NOT NULL UNIQUE,
  head_sha TEXT,
  default_branch TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS commits (
  id SERIAL PRIMARY KEY,
  repo_id INT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  sha TEXT NOT NULL,
  author_name TEXT,
  author_email TEXT,
  authored_at TIMESTAMPTZ,
  message TEXT,
  UNIQUE (repo_id, sha)
);

CREATE TABLE IF NOT EXISTS commit_files (
  id SERIAL PRIMARY KEY,
  commit_id INT NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  change_type TEXT,
  additions INT,
  deletions INT,
  diff TEXT
);

CREATE TABLE IF NOT EXISTS pull_requests (
  id SERIAL PRIMARY KEY,
  repo_id INT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  number INT NOT NULL,
  title TEXT,
  body TEXT,
  state TEXT,
  author TEXT,
  created_at TIMESTAMPTZ,
  merged_at TIMESTAMPTZ,
  url TEXT,
  UNIQUE (repo_id, number)
);

CREATE TABLE IF NOT EXISTS issues (
  id SERIAL PRIMARY KEY,
  repo_id INT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  number INT NOT NULL,
  title TEXT,
  body TEXT,
  state TEXT,
  author TEXT,
  created_at TIMESTAMPTZ,
  url TEXT,
  UNIQUE (repo_id, number)
);

CREATE TABLE IF NOT EXISTS jobs (
  id SERIAL PRIMARY KEY,
  repo_id INT REFERENCES repos(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'queued',
  progress TEXT,
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_commits_repo ON commits(repo_id);
CREATE INDEX IF NOT EXISTS idx_commit_files_commit ON commit_files(commit_id);
CREATE INDEX IF NOT EXISTS idx_commit_files_path ON commit_files(path);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS url TEXT;

CREATE TABLE IF NOT EXISTS chunks (
  id SERIAL PRIMARY KEY,
  repo_id INT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  ref_key TEXT NOT NULL,
  title TEXT,
  content TEXT NOT NULL,
  url TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  embedding vector(384),
  tsv tsvector GENERATED ALWAYS AS (
    to_tsvector('english', coalesce(title, '') || ' ' || content)
  ) STORED
);

CREATE INDEX IF NOT EXISTS idx_chunks_repo_kind ON chunks(repo_id, kind);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON chunks USING gin (tsv);
ALTER TABLE repos ADD COLUMN IF NOT EXISTS index_revision BIGINT NOT NULL DEFAULT 0;
ALTER TABLE pull_requests ADD COLUMN IF NOT EXISTS comments TEXT;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS comments TEXT;
ALTER TABLE commit_files ADD COLUMN IF NOT EXISTS previous_path TEXT;

CREATE INDEX IF NOT EXISTS idx_commit_files_previous_path ON commit_files(previous_path);
CREATE INDEX IF NOT EXISTS idx_jobs_url_status ON jobs(lower(url), status);
CREATE INDEX IF NOT EXISTS idx_chunks_repo_path ON chunks(repo_id, (metadata->>'path'));

CREATE TABLE IF NOT EXISTS answer_cache (
  key TEXT PRIMARY KEY,
  repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  response JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_answer_cache_repo ON answer_cache(repo_id);
CREATE INDEX IF NOT EXISTS idx_answer_cache_created ON answer_cache(created_at);

CREATE TABLE IF NOT EXISTS request_limits (
  client_key TEXT NOT NULL,
  bucket BIGINT NOT NULL,
  count INTEGER NOT NULL,
  PRIMARY KEY (client_key, bucket)
);
CREATE INDEX IF NOT EXISTS idx_request_limits_window ON request_limits(bucket);

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS progress_percent SMALLINT NOT NULL DEFAULT 0
  CHECK (progress_percent BETWEEN 0 AND 100);
UPDATE jobs SET progress_percent = 100 WHERE status = 'done' AND progress_percent <> 100;

ALTER TABLE repos ADD COLUMN IF NOT EXISTS file_index_version SMALLINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS repo_files (
  repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  content_status TEXT NOT NULL,
  PRIMARY KEY (repo_id, path)
);
CREATE INDEX IF NOT EXISTS idx_repo_files_lower_path ON repo_files(repo_id, lower(path));
CREATE INDEX IF NOT EXISTS idx_repo_files_basename
  ON repo_files(repo_id, lower(regexp_replace(path, '^.*/', '')));

CREATE TABLE IF NOT EXISTS user_workspaces (
  subject TEXT PRIMARY KEY,
  revision BIGINT NOT NULL DEFAULT 0,
  history JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Each pair keeps its Google workspace as the canonical row.
CREATE TABLE IF NOT EXISTS workspace_links (
    google_subject TEXT PRIMARY KEY,
    github_subject TEXT NOT NULL UNIQUE,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- An existing public index alone never grants access. Only new requests are enrolled.
CREATE TABLE IF NOT EXISTS workspace_jobs (
    subject TEXT NOT NULL,
    job_id INT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    PRIMARY KEY (subject, job_id)
);
CREATE INDEX IF NOT EXISTS workspace_jobs_job ON workspace_jobs(job_id);
CREATE OR REPLACE VIEW account_jobs AS
SELECT w.subject AS requester, w.job_id, coalesce(l.google_subject, w.subject) AS workspace
FROM workspace_jobs w LEFT JOIN workspace_links l ON l.github_subject = w.subject;
CREATE OR REPLACE VIEW account_repos AS
SELECT DISTINCT a.workspace, j.repo_id FROM account_jobs a JOIN jobs j ON j.id = a.job_id
WHERE j.status = 'done' AND j.repo_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_jobs_done_repo_time ON jobs(repo_id, updated_at DESC) WHERE status = 'done';
CREATE INDEX IF NOT EXISTS idx_request_limits_bucket ON request_limits(bucket);
