CREATE TABLE IF NOT EXISTS written_resumes (
    uid BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    id TEXT UNIQUE NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS resume_source_preferences (
    uid BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('pdf','written','none'))
);
