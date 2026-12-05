BEGIN;
ALTER TABLE public.export_jobs DROP CONSTRAINT IF EXISTS export_jobs_format_check;
ALTER TABLE public.export_jobs ADD CONSTRAINT export_jobs_format_check CHECK(format IN ('dxf','dwg','ifc','pdf','revit_package','csv','json','zip'));
NOTIFY pgrst,'reload schema';
COMMIT;
