-- V36. Manual review metadata, not proof of source authenticity.
-- Execute in pgAdmin as database owner after migration 011.
BEGIN;
CREATE TABLE IF NOT EXISTS public.outcome_source_review (
    import_id BIGINT PRIMARY KEY REFERENCES public.outcome_import_audit(import_id),
    decision VARCHAR(16) NOT NULL CHECK (decision IN ('REVIEWED','REJECTED')),
    evidence_ref VARCHAR(200) NOT NULL CHECK (length(trim(evidence_ref)) BETWEEN 5 AND 200),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
GRANT SELECT,INSERT ON public.outcome_source_review TO employer_app;
COMMIT;
