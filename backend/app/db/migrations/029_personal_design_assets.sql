BEGIN;
CREATE TABLE public.room_templates (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
 category text NOT NULL CHECK (category IN ('residential','commercial','industrial','other')),
 spec jsonb NOT NULL CHECK (jsonb_typeof(spec)='object' AND octet_length(spec::text)<=8192),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(user_id,name)
);
CREATE INDEX room_templates_owner_updated ON public.room_templates(user_id,updated_at DESC);
CREATE TABLE public.profile_avatars (
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 image_base64 text NOT NULL CHECK (char_length(image_base64) BETWEEN 1 AND 400000),
 kind text NOT NULL CHECK (kind IN ('initials','photo')),
 updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.room_templates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profile_avatars ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.room_templates,public.profile_avatars FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT,INSERT,UPDATE,DELETE ON public.room_templates,public.profile_avatars TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
