BEGIN;
CREATE TABLE public.notification_email_preferences (
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 enabled boolean NOT NULL DEFAULT false,
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE public.notification_email_outbox (
 notification_id uuid PRIMARY KEY REFERENCES public.notifications(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','retry','provider_accepted','failed','suppressed')),
 attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
 claim_token uuid,
 lease_until timestamptz,
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 provider_message_id uuid
);
CREATE INDEX notification_email_outbox_queue ON public.notification_email_outbox(next_attempt_at,created_at) WHERE status IN ('pending','retry','sending');
ALTER TABLE public.notification_email_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notification_email_outbox ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.notification_email_preferences,public.notification_email_outbox FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT,INSERT,UPDATE ON public.notification_email_preferences,public.notification_email_outbox TO service_role;
-- No tenant email or engineering data leaves the application through this path.
-- Recheck the current event, explicit opt-in and residency on every attempt.
CREATE FUNCTION public.krafzen_notification_email_allowed(p_user uuid,p_notification uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path='' AS $$
 SELECT EXISTS(
 SELECT 1 FROM public.notifications n
 JOIN public.notification_email_preferences e ON e.user_id=n.user_id AND e.enabled
 LEFT JOIN public.notification_preferences pref ON pref.user_id=n.user_id
 WHERE n.id=p_notification AND n.user_id=p_user AND n.type IN
 ('import_completed','import_failed','export_completed','export_failed','export_requires_review','revision_update','review_completed','review_update','billing_update','field_update','project_assignment','validation_update','compliance_update','bim_validation')
 AND CASE
 WHEN n.type IN ('import_completed','import_failed') THEN COALESCE(pref.imports,true)
 WHEN n.type IN ('export_completed','export_failed') THEN COALESCE(pref.exports,true)
 WHEN n.type IN ('export_requires_review','revision_update','review_completed','review_update') THEN COALESCE(pref.reviews,true)
 WHEN n.type='billing_update' THEN COALESCE(pref.billing,true)
 WHEN n.type='field_update' THEN COALESCE(pref.field,true)
 WHEN n.type='project_assignment' THEN COALESCE(pref.collaboration,true)
 ELSE COALESCE(pref.validation,true) END
 AND (n.project_id IS NULL OR EXISTS (SELECT 1 FROM public.projects p WHERE p.id=n.project_id AND p.user_id=p_user AND p.workspace_id IS NULL))
 AND NOT EXISTS (SELECT 1 FROM public.organization_residency r JOIN public.workspaces w ON w.id=r.organization_id
 LEFT JOIN public.workspace_members m ON m.workspace_id=w.id AND m.user_id=p_user
 WHERE w.owner_id=p_user OR m.user_id=p_user)
 );
$$;
CREATE FUNCTION public.krafzen_enqueue_notification_email() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
 IF public.krafzen_notification_email_allowed(NEW.user_id,NEW.id) THEN
  INSERT INTO public.notification_email_outbox(notification_id,user_id) VALUES(NEW.id,NEW.user_id) ON CONFLICT(notification_id) DO NOTHING;
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER krafzen_enqueue_notification_email AFTER INSERT ON public.notifications FOR EACH ROW EXECUTE FUNCTION public.krafzen_enqueue_notification_email();
CREATE FUNCTION public.krafzen_claim_notification_email()
RETURNS SETOF public.notification_email_outbox LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
 -- Retry only inside a six-hour window, shorter than the provider's
 -- documented 24-hour idempotency period. Never replay an old ambiguous send.
 UPDATE public.notification_email_outbox SET status='failed',claim_token=NULL,lease_until=NULL,updated_at=now()
 WHERE status IN ('pending','retry','sending') AND (status<>'sending' OR lease_until<now())
 AND (created_at<now()-interval '6 hours' OR attempts>=5);
 RETURN QUERY WITH candidate AS (
  SELECT q.notification_id FROM public.notification_email_outbox q
  WHERE q.status IN ('pending','retry','sending') AND q.attempts<5 AND q.created_at>=now()-interval '6 hours'
  AND q.next_attempt_at<=now() AND (q.status<>'sending' OR q.lease_until<now())
  ORDER BY q.created_at,q.notification_id LIMIT 1 FOR UPDATE SKIP LOCKED
 )
 UPDATE public.notification_email_outbox q SET status='sending',attempts=q.attempts+1,
 claim_token=gen_random_uuid(),lease_until=now()+interval '2 minutes',updated_at=now()
 FROM candidate c WHERE q.notification_id=c.notification_id RETURNING q.*;
END;
$$;
CREATE FUNCTION public.krafzen_finish_notification_email(p_notification uuid,p_claim uuid,p_status text,p_provider uuid)
RETURNS SETOF public.notification_email_outbox LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$
 UPDATE public.notification_email_outbox q SET
 status=CASE WHEN p_status='retry' AND q.attempts>=5 THEN 'failed' ELSE p_status END,
 provider_message_id=CASE WHEN p_status='provider_accepted' THEN p_provider ELSE NULL END,
 next_attempt_at=now()+make_interval(mins=>least(60,2^q.attempts::integer)::integer),
 claim_token=NULL,lease_until=NULL,updated_at=now()
 WHERE q.notification_id=p_notification AND q.claim_token=p_claim AND q.status='sending'
 AND p_status IN ('provider_accepted','retry','failed','suppressed')
 AND (p_status<>'provider_accepted' OR p_provider IS NOT NULL) RETURNING q.*;
$$;
REVOKE ALL ON FUNCTION public.krafzen_notification_email_allowed(uuid,uuid),public.krafzen_enqueue_notification_email(),public.krafzen_claim_notification_email(),public.krafzen_finish_notification_email(uuid,uuid,text,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.krafzen_notification_email_allowed(uuid,uuid),public.krafzen_enqueue_notification_email(),public.krafzen_claim_notification_email(),public.krafzen_finish_notification_email(uuid,uuid,text,uuid) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
