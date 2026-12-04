BEGIN;
-- Explicit grants do not give the assignee access to the owner's other project files.
-- Keep historical records when membership is removed; a new membership ID cannot
-- reactivate a previous grant. All external access is through paid authenticated APIs.
CREATE TABLE public.project_file_shares (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 project_id uuid NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
 file_id uuid NOT NULL REFERENCES public.files(id) ON DELETE CASCADE,
 workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
 membership_id uuid REFERENCES public.workspace_members(id) ON DELETE SET NULL,
 owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 grantee_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 discipline text NOT NULL CHECK (discipline IN ('architecture','structural','mechanical','electrical','plumbing','site','other')),
 permission text NOT NULL CHECK(permission IN ('view','review','edit')),
 created_at timestamptz NOT NULL DEFAULT now(),
 revoked_at timestamptz
);
CREATE UNIQUE INDEX project_file_shares_active_idx ON public.project_file_shares(file_id,membership_id) WHERE revoked_at IS NULL;
CREATE INDEX project_file_shares_member_idx ON public.project_file_shares(grantee_id,created_at DESC);
CREATE INDEX project_file_shares_owner_idx ON public.project_file_shares(owner_id,created_at DESC);
CREATE TABLE public.project_file_share_comments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 share_id uuid NOT NULL REFERENCES public.project_file_shares(id) ON DELETE CASCADE,
 author_id uuid NOT NULL REFERENCES auth.users(id),
 file_version integer NOT NULL CHECK(file_version>0),
 body text NOT NULL CHECK(char_length(btrim(body)) BETWEEN 1 AND 4000),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE public.project_file_share_revisions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 share_id uuid NOT NULL REFERENCES public.project_file_shares(id) ON DELETE CASCADE,
 revision_file_id uuid NOT NULL UNIQUE REFERENCES public.files(id) ON DELETE CASCADE,
 submitted_by uuid NOT NULL REFERENCES auth.users(id),
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.project_file_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.project_file_share_comments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.project_file_share_revisions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.project_file_shares,public.project_file_share_comments,public.project_file_share_revisions FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT,INSERT,UPDATE ON public.project_file_shares TO service_role;
GRANT SELECT,INSERT ON public.project_file_share_comments,public.project_file_share_revisions TO service_role;

CREATE FUNCTION public.krafzen_share_role_capability(p_role text,p_discipline text)
RETURNS integer LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path='' AS $$
 SELECT CASE
 WHEN p_role IN ('admin','member','project_manager','bim_coordinator') THEN 3
 WHEN p_role='architect' AND p_discipline='architecture' THEN 3
 WHEN p_role='engineer' AND p_discipline IN ('structural','mechanical','electrical','plumbing','site') THEN 3
 WHEN p_role='reviewer' THEN 2
 WHEN p_role IN ('viewer','architect','engineer') THEN 1
 ELSE 0 END;
$$;
CREATE FUNCTION public.krafzen_file_share_access(p_actor uuid,p_share uuid,p_limit integer,p_offset integer)
RETURNS TABLE(id uuid,project_id uuid,owner_id uuid,grantee_id uuid,workspace_id uuid,member_role text,discipline text,permission text,project_title text,file_id uuid,job_id uuid,name text,file_type text,source_version integer,size_bytes bigint,bucket text,path text,can_review boolean,can_edit boolean)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path='' AS $$
 SELECT g.id,g.project_id,g.owner_id,g.grantee_id,g.workspace_id,m.role,g.discipline,g.permission,
        COALESCE(p.title,'Shared project'),f.id,j.id,f.name,f.file_type,COALESCE(f.version,1),f.size_bytes,f.bucket,f.path,
        (g.owner_id=p_actor OR (g.permission IN ('review','edit') AND public.krafzen_share_role_capability(m.role,g.discipline)>=2)),
        (g.grantee_id=p_actor AND g.permission='edit' AND public.krafzen_share_role_capability(m.role,g.discipline)>=3)
 FROM public.project_file_shares g
 JOIN public.projects p ON p.id=g.project_id AND p.user_id=g.owner_id AND p.workspace_id IS NULL AND p.archived_at IS NULL
 JOIN public.workspaces w ON w.id=g.workspace_id AND w.owner_id=g.owner_id
 JOIN public.workspace_members m ON m.id=g.membership_id AND m.workspace_id=g.workspace_id AND m.user_id=g.grantee_id
 JOIN public.files f ON f.id=g.file_id AND f.archived_at IS NULL AND f.file_type IN ('dxf','ifc')
 JOIN public.jobs j ON j.id=f.job_id AND j.project_id=p.id AND (f.project_id IS NULL OR f.project_id=p.id)
 WHERE g.revoked_at IS NULL AND (g.owner_id=p_actor OR (g.grantee_id=p_actor AND public.krafzen_share_role_capability(m.role,g.discipline)>0))
 AND (p_share IS NULL OR g.id=p_share)
 ORDER BY g.created_at DESC,g.id DESC LIMIT least(greatest(p_limit,1),100) OFFSET greatest(p_offset,0);
$$;
CREATE FUNCTION public.krafzen_create_file_share(p_actor uuid,p_workspace uuid,p_project uuid,p_file uuid,p_member uuid,p_discipline text,p_permission text)
RETURNS SETOF public.project_file_shares LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$
 INSERT INTO public.project_file_shares(project_id,file_id,workspace_id,membership_id,owner_id,grantee_id,discipline,permission)
 SELECT p.id,f.id,w.id,m.id,p_actor,m.user_id,p_discipline,p_permission
 FROM public.projects p JOIN public.workspaces w ON w.id=p_workspace AND w.owner_id=p_actor
 JOIN public.workspace_members m ON m.workspace_id=w.id AND m.user_id=p_member
 JOIN public.jobs j ON j.project_id=p.id
 JOIN public.files f ON f.job_id=j.id AND f.id=p_file AND f.archived_at IS NULL AND (f.project_id IS NULL OR f.project_id=p.id)
 WHERE p.id=p_project AND p.user_id=p_actor AND p.workspace_id IS NULL AND p.archived_at IS NULL AND m.user_id<>p_actor
 AND f.file_type IN ('dxf','ifc') AND f.size_bytes BETWEEN 1 AND 41943040
 AND public.krafzen_share_role_capability(m.role,p_discipline)>=CASE p_permission WHEN 'view' THEN 1 WHEN 'review' THEN 2 WHEN 'edit' THEN 3 ELSE 99 END
 ON CONFLICT(file_id,membership_id) WHERE revoked_at IS NULL DO NOTHING RETURNING *;
$$;
CREATE FUNCTION public.krafzen_revoke_file_share(p_actor uuid,p_share uuid)
RETURNS SETOF public.project_file_shares LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$
 UPDATE public.project_file_shares SET revoked_at=now() WHERE id=p_share AND owner_id=p_actor AND revoked_at IS NULL RETURNING *;
$$;
-- Lock the current membership, grant, project and file for mutations, so
-- a revoked grant or downgraded role cannot commit a concurrent write.
CREATE FUNCTION public.krafzen_lock_file_share(p_actor uuid,p_share uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
 PERFORM g.id FROM public.project_file_shares g
 JOIN public.workspace_members m ON m.id=g.membership_id AND m.workspace_id=g.workspace_id AND m.user_id=g.grantee_id
 JOIN public.projects p ON p.id=g.project_id AND p.user_id=g.owner_id AND p.archived_at IS NULL AND p.workspace_id IS NULL
 JOIN public.files f ON f.id=g.file_id AND f.archived_at IS NULL
 JOIN public.workspaces w ON w.id=g.workspace_id AND w.owner_id=g.owner_id
 WHERE g.id=p_share AND g.revoked_at IS NULL AND p_actor IN (g.owner_id,g.grantee_id)
 FOR UPDATE OF g,p,f,m,w;
 RETURN FOUND;
END;
$$;
CREATE FUNCTION public.krafzen_add_share_comment(p_actor uuid,p_share uuid,p_body text)
RETURNS SETOF public.project_file_share_comments LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
 IF NOT public.krafzen_lock_file_share(p_actor,p_share) THEN RETURN; END IF;
 RETURN QUERY INSERT INTO public.project_file_share_comments(share_id,author_id,file_version,body)
 SELECT a.id,p_actor,a.source_version,btrim(p_body)
 FROM public.krafzen_file_share_access(p_actor,p_share,1,0) a WHERE a.can_review
 RETURNING *;
END;
$$;
CREATE FUNCTION public.krafzen_submit_shared_revision(p_actor uuid,p_share uuid,p_new_file uuid,p_name text,p_bucket text,p_path text,p_size bigint,p_mime text,p_metadata jsonb)
RETURNS SETOF public.files LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE a record; next_version integer; saved public.files;
BEGIN
 IF NOT public.krafzen_lock_file_share(p_actor,p_share) THEN RETURN; END IF;
 SELECT * INTO a FROM public.krafzen_file_share_access(p_actor,p_share,1,0);
 IF NOT FOUND OR NOT a.can_edit THEN RETURN; END IF;
 IF (p_size < 1 OR p_size > (CASE WHEN a.file_type='dxf' THEN 26214400 ELSE 41943040 END))
 OR p_path <> a.owner_id::text||'/'||a.project_id::text||'/imports/'||a.job_id::text||'/shared_'||p_new_file::text||'.'||a.file_type
 OR p_bucket<>a.bucket OR (p_metadata->>'malware_scan_completed') IS DISTINCT FROM 'true'
 OR char_length(btrim(p_name)) NOT BETWEEN 1 AND 250 THEN RETURN; END IF;
 PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(a.job_id::text,0));
 SELECT greatest(a.source_version,COALESCE(max(f.version),0))+1 INTO next_version FROM public.files f WHERE f.job_id=a.job_id;
 INSERT INTO public.files(id,job_id,project_id,bucket,path,name,file_type,mime_type,size_bytes,version,approval_state,import_metadata)
 VALUES(p_new_file,a.job_id,a.project_id,p_bucket,p_path,p_name,a.file_type,p_mime,p_size,next_version,'pending_review',
        p_metadata||jsonb_build_object('source_file_id',a.file_id,'source_file_version',a.source_version,'submitted_by',p_actor,'share_id',a.id))
 RETURNING * INTO saved;
 INSERT INTO public.project_file_share_revisions(share_id,revision_file_id,submitted_by) VALUES(a.id,saved.id,p_actor);
 RETURN NEXT saved;
END;
$$;
REVOKE ALL ON FUNCTION public.krafzen_share_role_capability(text,text),public.krafzen_file_share_access(uuid,uuid,integer,integer),public.krafzen_create_file_share(uuid,uuid,uuid,uuid,uuid,text,text),public.krafzen_revoke_file_share(uuid,uuid),public.krafzen_lock_file_share(uuid,uuid),public.krafzen_add_share_comment(uuid,uuid,text),public.krafzen_submit_shared_revision(uuid,uuid,uuid,text,text,text,bigint,text,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.krafzen_share_role_capability(text,text),public.krafzen_file_share_access(uuid,uuid,integer,integer),public.krafzen_create_file_share(uuid,uuid,uuid,uuid,uuid,text,text),public.krafzen_revoke_file_share(uuid,uuid),public.krafzen_lock_file_share(uuid,uuid),public.krafzen_add_share_comment(uuid,uuid,text),public.krafzen_submit_shared_revision(uuid,uuid,uuid,text,text,text,bigint,text,jsonb) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
