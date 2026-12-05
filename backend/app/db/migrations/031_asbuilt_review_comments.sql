BEGIN;
CREATE TABLE IF NOT EXISTS public.asbuilt_review_comments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 comparison_id uuid NOT NULL REFERENCES public.asbuilt_comparisons(id) ON DELETE CASCADE,
 created_by uuid NOT NULL REFERENCES auth.users(id),
 body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 4000 AND btrim(body) <> ''),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS asbuilt_review_comments_comparison_idx ON public.asbuilt_review_comments(comparison_id,created_at,id);
ALTER TABLE public.asbuilt_review_comments ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.asbuilt_review_comments FROM PUBLIC,anon,authenticated;
GRANT SELECT,INSERT ON public.asbuilt_review_comments TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
