-- V40. Attribution of manual source reviews to a locally authenticated account.
-- Run only after migration 013, with authorization configured for new reviews.
-- Historical decisions stay unattributed; never infer an actor retroactively.
BEGIN;
ALTER TABLE public.outcome_source_review
    ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR(100),
    ADD COLUMN IF NOT EXISTS reviewer_role VARCHAR(16);
ALTER TABLE public.outcome_source_review
    DROP CONSTRAINT IF EXISTS ck_outcome_review_actor_pair;
ALTER TABLE public.outcome_source_review
    ADD CONSTRAINT ck_outcome_review_actor_pair CHECK (
        (reviewed_by IS NULL AND reviewer_role IS NULL) OR
        (reviewed_by IS NOT NULL AND length(trim(reviewed_by)) > 0 AND reviewer_role = 'admin')
    );
COMMIT;
