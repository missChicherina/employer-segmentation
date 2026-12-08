-- V35. Execute once in pgAdmin in employer_segmentation as postgres/table owner.
-- Mark the known accidental educational import, if it has not been deleted yet.
-- This script does not delete any records. Existing other imports default to real
-- but are not independently verified by the application.
BEGIN;
ALTER TABLE public.outcome_import_audit
    ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE public.outcome_import_audit
   SET is_demo=TRUE
 WHERE batch_id=6
   AND sha256='3155975f4ff65618232d284375de6958a6881dbaca1c3c2199adf34e91c9b66e'
   AND record_count=12 AND b2b_count=6 AND payroll_count=6
   AND pending_count=12 AND won_count=0 AND lost_count=0;
GRANT SELECT, INSERT ON public.outcome_import_audit TO employer_app;
COMMIT;
-- Verify manually: SELECT import_id,batch_id,is_demo FROM public.outcome_import_audit ORDER BY import_id;
