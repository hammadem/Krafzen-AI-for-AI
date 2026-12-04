BEGIN;
ALTER TABLE public.workspace_members DROP CONSTRAINT workspace_members_role_check;
ALTER TABLE public.workspace_members ADD CONSTRAINT workspace_members_role_check CHECK(role IN ('admin','member','project_manager','architect','engineer','bim_coordinator','reviewer','viewer'));
ALTER TABLE public.workspace_invites DROP CONSTRAINT workspace_invites_role_check;
ALTER TABLE public.workspace_invites ADD CONSTRAINT workspace_invites_role_check CHECK(role IN ('admin','member','project_manager','architect','engineer','bim_coordinator','reviewer','viewer'));
CREATE FUNCTION public.krafzen_role_can_accept_task(p_role text,p_discipline text)
RETURNS boolean LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path='' AS $$
 SELECT COALESCE(p_role IN ('admin','member','project_manager','bim_coordinator','reviewer')
 OR (p_role='architect' AND p_discipline='architecture')
 OR (p_role='engineer' AND p_discipline IN ('structural','mechanical','electrical','plumbing','site')),false);
$$;
REVOKE ALL ON FUNCTION public.krafzen_role_can_accept_task(text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.krafzen_role_can_accept_task(text,text) TO service_role;
CREATE OR REPLACE FUNCTION public.krafzen_assign_project_task(p_actor uuid, p_project uuid, p_workspace uuid, p_assignee uuid, p_title text, p_discipline text)
RETURNS SETOF public.project_assignments
LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$
 INSERT INTO public.project_assignments(project_id, workspace_id, assignee_id, assigned_by, title, discipline)
 SELECT p.id,w.id,m.user_id,p_actor,btrim(p_title),p_discipline
 FROM public.projects p
 JOIN public.workspaces w ON w.id=p_workspace AND w.owner_id=p_actor
 JOIN public.workspace_members m ON m.workspace_id=w.id AND m.user_id=p_assignee AND public.krafzen_role_can_accept_task(m.role,p_discipline)
 WHERE p.id=p_project AND p.user_id=p_actor AND p.archived_at IS NULL
 AND p.workspace_id IS NULL AND p_actor<>p_assignee
 RETURNING *;
$$;
CREATE OR REPLACE FUNCTION public.krafzen_list_project_tasks(p_actor uuid, p_limit integer, p_offset integer)
RETURNS TABLE(id uuid,project_id uuid,workspace_id uuid,assignee_id uuid,assigned_by uuid,title text,discipline text,status text,created_at timestamptz,updated_at timestamptz,project_title text,can_update boolean)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $$
 SELECT a.id,a.project_id,a.workspace_id,a.assignee_id,a.assigned_by,a.title,a.discipline,a.status,a.created_at,a.updated_at,
 COALESCE(p.title,'Shared project'),
 (a.assigned_by=p_actor OR (a.assignee_id=p_actor AND public.krafzen_role_can_accept_task(m.role,a.discipline)))
 FROM public.project_assignments a
 JOIN public.projects p ON p.id=a.project_id AND p.user_id=a.assigned_by AND p.archived_at IS NULL AND p.workspace_id IS NULL
 JOIN public.workspaces w ON w.id=a.workspace_id AND w.owner_id=a.assigned_by
 JOIN public.workspace_members m ON m.workspace_id=a.workspace_id AND m.user_id=a.assignee_id
 WHERE a.assigned_by=p_actor OR a.assignee_id=p_actor
 ORDER BY a.created_at DESC,a.id DESC LIMIT least(greatest(p_limit,1),100) OFFSET greatest(p_offset,0);
$$;
CREATE OR REPLACE FUNCTION public.krafzen_update_project_task(p_actor uuid,p_task uuid,p_expected text,p_status text)
RETURNS SETOF public.project_assignments
LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$
 UPDATE public.project_assignments a SET status=p_status,updated_at=now()
 FROM public.projects p, public.workspaces w, public.workspace_members m
 WHERE a.id=p_task AND a.status=p_expected
 AND p.id=a.project_id AND p.user_id=a.assigned_by AND p.archived_at IS NULL AND p.workspace_id IS NULL
 AND w.id=a.workspace_id AND w.owner_id=a.assigned_by
 AND m.workspace_id=a.workspace_id AND m.user_id=a.assignee_id
 AND (
   (a.assignee_id=p_actor AND public.krafzen_role_can_accept_task(m.role,a.discipline) AND
       ((p_expected='assigned' AND p_status='in_progress') OR (p_expected='in_progress' AND p_status='submitted')))
   OR (a.assigned_by=p_actor AND
       ((p_expected='submitted' AND p_status IN ('completed','in_progress')) OR (p_expected='completed' AND p_status='in_progress')))
 )
 RETURNING a.*;
$$;

REVOKE ALL ON FUNCTION public.krafzen_assign_project_task(uuid,uuid,uuid,uuid,text,text),public.krafzen_list_project_tasks(uuid,integer,integer),public.krafzen_update_project_task(uuid,uuid,text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.krafzen_assign_project_task(uuid,uuid,uuid,uuid,text,text),public.krafzen_list_project_tasks(uuid,integer,integer),public.krafzen_update_project_task(uuid,uuid,text,text) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
