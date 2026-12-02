BEGIN;
ALTER TABLE public.notification_preferences ADD COLUMN IF NOT EXISTS billing boolean NOT NULL DEFAULT true;
ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS event_key text;
CREATE UNIQUE INDEX IF NOT EXISTS notifications_unique_event_per_user ON public.notifications(user_id,event_key);
CREATE OR REPLACE FUNCTION public.krafzen_notification_preference_gate() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE prefs public.notification_preferences;
BEGIN
 SELECT * INTO prefs FROM public.notification_preferences WHERE user_id=NEW.user_id;
 IF NOT FOUND THEN RETURN NEW; END IF;
 IF (NEW.type IN ('import_completed','import_failed') AND NOT prefs.imports)
 OR (NEW.type IN ('export_completed','export_failed') AND NOT prefs.exports)
 OR (NEW.type IN ('review_update','export_requires_review','review_completed','revision_update') AND NOT prefs.reviews)
 OR (NEW.type='billing_update' AND NOT prefs.billing)
 OR (NEW.type='field_update' AND NOT prefs.field)
 OR (NEW.type IN ('project_assignment','project_invitation','member_joined') AND NOT prefs.collaboration)
 OR (NEW.type IN ('validation_update','compliance_update','bim_validation') AND NOT prefs.validation)
 THEN RETURN NULL; END IF;
 RETURN NEW;
END $$;

-- Applied verified payment events only. No invoice amounts, provider secrets,
-- unverified events, or customer data are copied into the notification.
CREATE OR REPLACE FUNCTION public.krafzen_billing_notification() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE event_message text;
BEGIN
 IF NEW.outcome <> 'applied' OR OLD.outcome='applied' THEN RETURN NEW; END IF;
 event_message=CASE NEW.event_kind
   WHEN 'paid' THEN 'A verified subscription payment activated or renewed your paid access.'
   WHEN 'past_due' THEN 'Your subscription is past due. Paid workspace access is restricted.'
   WHEN 'canceled' THEN 'Your subscription was canceled or expired. Paid workspace access is restricted.'
   ELSE NULL END;
 IF event_message IS NULL THEN RETURN NEW; END IF;
 INSERT INTO public.notifications(user_id,type,message,metadata,event_key)
 VALUES(NEW.user_id,'billing_update',event_message,jsonb_build_object('event_kind',NEW.event_kind),
        'billing:'||NEW.provider||':'||NEW.event_id)
 ON CONFLICT(user_id,event_key) DO NOTHING;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS krafzen_billing_notification ON public.payment_webhook_events;
CREATE TRIGGER krafzen_billing_notification AFTER UPDATE OF outcome ON public.payment_webhook_events
FOR EACH ROW EXECUTE FUNCTION public.krafzen_billing_notification();
-- Canonical persisted audit events, never browser claims. Notify the verified
-- project owner, without including source filenames or contents. Re-opening
-- the same unchanged review does not generate another inbox item.
CREATE OR REPLACE FUNCTION public.krafzen_review_revision_notification() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE recipient uuid; event_kind text; event_message text; identity text;
BEGIN
 IF NEW.project_id IS NULL OR NEW.file_id IS NULL THEN RETURN NEW; END IF;
 IF NEW.action='file.version_created' THEN
  event_kind='revision_update'; event_message='A new drawing or model revision was saved.';
  identity='revision:created:'||NEW.file_id::text;
 ELSIF NEW.action IN ('revision.reviewed','revision.approved','revision.rejected') THEN
  event_kind='revision_update'; event_message='A drawing revision review state changed.';
  identity='revision:'||NEW.action||':'||NEW.file_id::text;
 ELSIF NEW.action='review.screen_completed' AND COALESCE(NEW.metadata->>'source_sha256','') ~ '^[a-f0-9]{64}$' THEN
  event_kind='review_completed'; event_message='A source-based drawing screen completed. Review its findings in the workspace.';
  identity='review:'||NEW.file_id::text||':'||(NEW.metadata->>'source_sha256');
 ELSE RETURN NEW; END IF;
 SELECT p.user_id INTO recipient FROM public.projects p WHERE p.id=NEW.project_id;
 IF recipient IS NULL THEN RETURN NEW; END IF;
 INSERT INTO public.notifications(user_id,type,message,project_id,metadata,event_key)
 VALUES(recipient,event_kind,event_message,NEW.project_id,jsonb_build_object('source_id',NEW.file_id),identity)
 ON CONFLICT(user_id,event_key) DO NOTHING;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS krafzen_review_revision_notification ON public.activity_events;
CREATE TRIGGER krafzen_review_revision_notification AFTER INSERT ON public.activity_events
FOR EACH ROW EXECUTE FUNCTION public.krafzen_review_revision_notification();
REVOKE ALL ON FUNCTION public.krafzen_billing_notification(),public.krafzen_review_revision_notification() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.krafzen_billing_notification(),public.krafzen_review_revision_notification() TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
