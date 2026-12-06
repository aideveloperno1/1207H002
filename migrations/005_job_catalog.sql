CREATE SCHEMA IF NOT EXISTS job_catalog;
CREATE TABLE IF NOT EXISTS job_catalog.import_runs (
    batch_id text PRIMARY KEY, region text NOT NULL, snapshot_sha256 text NOT NULL,
    format_version integer NOT NULL, finished_at timestamptz NOT NULL DEFAULT now(),
    counts jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS job_catalog.postings (
    source text NOT NULL, source_job_id text NOT NULL, company text NOT NULL,
    title text NOT NULL, occupation text NOT NULL, duties text, experience text,
    education text, employment_type text, salary text, hours text, work_pattern text,
    workplace text, remote_possible boolean NOT NULL, documents text, source_url text NOT NULL,
    deadline_raw text NOT NULL, deadline_kind text NOT NULL, closes_at timestamptz,
    first_checked_at timestamptz NOT NULL, last_checked_at timestamptz NOT NULL,
    regions text[] NOT NULL, search_text text NOT NULL, search_text_hash text NOT NULL,
    posting_version text NOT NULL, last_batch text NOT NULL REFERENCES job_catalog.import_runs(batch_id),
    PRIMARY KEY(source, source_job_id),
    CHECK (first_checked_at <= last_checked_at),
    CHECK ((deadline_kind='fixed' AND closes_at IS NOT NULL) OR
           (deadline_kind IN ('until_filled','unknown') AND closes_at IS NULL))
);
CREATE TABLE IF NOT EXISTS job_catalog.import_issues (
    batch_id text NOT NULL REFERENCES job_catalog.import_runs(batch_id),
    source_job_id text NOT NULL, reason text NOT NULL, PRIMARY KEY(batch_id,source_job_id)
);
CREATE INDEX IF NOT EXISTS catalog_deadline ON job_catalog.postings(closes_at);
CREATE OR REPLACE VIEW job_catalog.recommendable_jobs_v1 AS
SELECT source || ':' || source_job_id AS posting_key, source, source_job_id, company,
       title, occupation, duties, experience, education, employment_type, salary,
       hours, work_pattern, workplace, remote_possible, documents, source_url,
       deadline_raw, deadline_kind, closes_at, last_checked_at, regions,
       search_text, search_text_hash, posting_version
FROM job_catalog.postings
WHERE (deadline_kind='fixed' AND closes_at > now())
   OR (deadline_kind='until_filled' AND last_checked_at > now() - interval '7 days');
REVOKE ALL ON SCHEMA job_catalog FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA job_catalog FROM PUBLIC;
GRANT USAGE ON SCHEMA job_catalog TO service03_catalog_importer, service03_catalog_reader, service03_app;
GRANT SELECT,INSERT,UPDATE ON job_catalog.import_runs,job_catalog.import_issues,job_catalog.postings TO service03_catalog_importer;
GRANT SELECT ON job_catalog.recommendable_jobs_v1 TO service03_catalog_importer,service03_catalog_reader,service03_app;
