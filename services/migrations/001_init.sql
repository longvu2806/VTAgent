-- Tenants, users and sign-in; documents and their versions; ingest jobs; conversations.
-- Every table holding a tenant's data carries tenant_id, and every query of the services filters by it.
-- The chunks themselves live in Qdrant (tenant_id in each point's payload); the original files on disk.

CREATE TABLE tenants (
  id          TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{1,39}$'),  -- also the folder of its files
  name        TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id             UUID PRIMARY KEY,
  email          TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
  name           TEXT NOT NULL DEFAULT '',
  password_hash  TEXT,                -- argon2id; NULL: signs in with Google only
  google_subject TEXT UNIQUE,         -- Google's stable user id, set at the first Google sign-in
  active         BOOLEAN NOT NULL DEFAULT TRUE,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE memberships (
  tenant_id   TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role        TEXT NOT NULL CHECK (role IN ('admin', 'member')),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, user_id)
);

CREATE TABLE sessions (
  token_hash  TEXT PRIMARY KEY,       -- sha256 of the token in the cookie; the token itself is never stored
  user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tenant_id   TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,  -- the tenant the user is working in
  expires_at  TIMESTAMPTZ NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX sessions_user ON sessions(user_id);

CREATE TABLE documents (
  id                  UUID PRIMARY KEY,
  tenant_id           TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  name                TEXT NOT NULL,  -- the file name of its first version, shown in lists
  current_version_id  UUID,           -- the version searched; NULL until one is indexed
  created_by          UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX documents_tenant ON documents(tenant_id, updated_at DESC);

CREATE TABLE document_versions (
  id           UUID PRIMARY KEY,      -- its hex form is the version_id of the chunks in Qdrant
  document_id  UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  tenant_id    TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  seq          INTEGER NOT NULL,      -- 1, 2, ... within the document
  sha256       TEXT NOT NULL,         -- the file's content, also its name in the blob store
  file_name    TEXT NOT NULL,
  size_bytes   BIGINT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('queued', 'indexing', 'ready', 'failed', 'superseded')),
  n_chunks     INTEGER,
  error        TEXT,
  uploaded_by  UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  indexed_at   TIMESTAMPTZ,
  UNIQUE (document_id, seq)
);
CREATE INDEX document_versions_sha ON document_versions(tenant_id, sha256);
ALTER TABLE documents ADD FOREIGN KEY (current_version_id) REFERENCES document_versions(id) ON DELETE SET NULL;

CREATE TABLE ingest_jobs (
  id           UUID PRIMARY KEY,
  tenant_id    TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  version_id   UUID NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  status       TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed')),
  attempts     INTEGER NOT NULL DEFAULT 0,
  error        TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at   TIMESTAMPTZ,
  finished_at  TIMESTAMPTZ
);
CREATE INDEX ingest_jobs_queue ON ingest_jobs(created_at) WHERE status = 'queued';

CREATE TABLE conversations (
  id          UUID PRIMARY KEY,
  tenant_id   TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title       TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX conversations_user ON conversations(tenant_id, user_id, updated_at DESC);

CREATE TABLE turns (
  id               UUID PRIMARY KEY,
  conversation_id  UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq              INTEGER NOT NULL,
  question         TEXT NOT NULL,
  answer           TEXT NOT NULL,
  trace            JSONB NOT NULL DEFAULT '{}',  -- what the agents decided
  timings          JSONB NOT NULL DEFAULT '{}',  -- seconds per stage
  latency_ms       INTEGER NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (conversation_id, seq)
);

CREATE TABLE citations (
  turn_id      UUID NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
  label        TEXT NOT NULL,           -- S1, S2, ... as written in the answer
  document_id  TEXT NOT NULL,           -- copied from the chunk: it stays readable after a new version
  version_id   TEXT NOT NULL,
  source       TEXT NOT NULL,
  section      TEXT NOT NULL DEFAULT '',
  page         INTEGER,
  text         TEXT NOT NULL,
  PRIMARY KEY (turn_id, label)
);
