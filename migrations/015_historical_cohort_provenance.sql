-- Historical SME archives: source audit for batch-level point-in-time research.
-- Only a bounded cohort extracted from an official archived ZIP is saved.
-- A source-index check documents provenance; it is not independent verification
-- of the exact moment every organization's attributes became available.
BEGIN;
CREATE TABLE IF NOT EXISTS public.historical_batch_source (
    batch_id BIGINT PRIMARY KEY REFERENCES public.import_batch(batch_id),
    source_url TEXT NOT NULL,
    snapshot_date DATE NOT NULL,
    reporting_year INTEGER NOT NULL CHECK (reporting_year BETWEEN 2000 AND 2100),
    source_index_verified BOOLEAN NOT NULL DEFAULT FALSE,
    verification_method VARCHAR(50) NOT NULL,
    cohort_size INTEGER NOT NULL CHECK (cohort_size BETWEEN 1 AND 1000),
    matched_count INTEGER NOT NULL CHECK (matched_count BETWEEN 1 AND 1000),
    member_count INTEGER NOT NULL CHECK (member_count >= 1),
    sample_sha256 VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (source_url LIKE 'https://file.nalog.ru/opendata/7707329152-rsmp/%'),
    CHECK (matched_count <= cohort_size)
);
GRANT SELECT, INSERT ON public.historical_batch_source TO employer_app;
COMMIT;
