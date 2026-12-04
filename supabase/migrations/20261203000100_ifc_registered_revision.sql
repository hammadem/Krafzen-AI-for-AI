BEGIN;
ALTER TABLE public.bim_spatial_screenings DROP CONSTRAINT bim_spatial_screenings_alignment_user_asserted_check;
ALTER TABLE public.bim_spatial_screenings ADD CONSTRAINT bim_spatial_screenings_alignment_evidence_check
CHECK (alignment_user_asserted=true OR (result->>'method'='ifc_guid_rigid_registered_revision_v1' AND result->'registration'->>'kind'='ifc_guid_rigid_registration' AND result->'registration'->>'physical_reference_verified'='false') IS TRUE);
COMMIT;
