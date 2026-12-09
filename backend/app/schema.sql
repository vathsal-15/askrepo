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