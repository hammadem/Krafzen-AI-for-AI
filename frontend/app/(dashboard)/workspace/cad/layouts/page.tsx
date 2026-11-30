"use client";

import {useEffect,useState} from "react";
import Link from "next/link";
import {useAuth} from "@/context/AuthContext";
import {assetRequest} from "@/lib/api/personalAssets";
import {getAllProjects,getAllJobs,getFileSignedUrl} from "@/lib/api/api";

type Project={id:string;input_text?:string|null};
type Job={id:string};
type Room={room_name:string;x_m:number;y_m:number;exterior_width_m:number;exterior_length_m:number;interior_clear_area_m2:number};
type Geometry={spec:unknown;spec_sha256:string;room_count:number;rooms:Room[];adjacencies:{room_a:string;room_b:string;paired_door_count:number;combined_wall_thickness_m:number}[];interior_clear_area_m2:number;requires_professional_review:boolean;limitations:string};
const example={name:"Two-room measured concept",rooms:[
    {room_name:"Office",x_m:0,y_m:0,exterior_width_m:5,exterior_length_m:4,wall_thickness_m:.2,openings:[{kind:"door",side:"east",offset_m:1,clear_width_m:.9},{kind:"window",side:"north",offset_m:2,clear_width_m:1.2}]},
    {room_name:"Meeting room",x_m:5,y_m:0,exterior_width_m:4,exterior_length_m:4,wall_thickness_m:.2,openings:[{kind:"door",side:"west",offset_m:1,clear_width_m:.9},{kind:"door",side:"south",offset_m:1,clear_width_m:.9}]}
]};

function list<T>(data:unknown):T[]{
    if(Array.isArray(data))return data as T[];
    if(data&&typeof data==="object")for(const key of ["projects","jobs","data","items"]){
        const item=(data as Record<string,unknown>)[key];
        if(Array.isArray(item))return item as T[];
    }
    return [];
}

export default function NativeLayoutPage(){
    const {user}=useAuth();
    return <LayoutWorkspace key={user?.userId||"anonymous"}/>;
}

function LayoutWorkspace(){
    const {user}=useAuth();
    const [projects,setProjects]=useState<Project[]>([]);
    const [jobs,setJobs]=useState<Job[]>([]);
    const [project,setProject]=useState("");
    const [job,setJob]=useState("");
    const [text,setText]=useState("");
    const [preview,setPreview]=useState<Geometry|null>(null);
    const [file,setFile]=useState("");
    const [download,setDownload]=useState("");
    const [busy,setBusy]=useState(false);
    const [error,setError]=useState("");
    const reset=()=>{setPreview(null);setFile("");setDownload("");};
    useEffect(()=>{
        if(!user?.access_token||!user.userId)return;
        const uid=user.userId;
        let active=true;
        void (async()=>{
            const all:Project[]=[];
            for(let page=1;page<=100;page++){
                const result=await getAllProjects(user,uid,page,100);
                if(!result.ok)throw Error(result.error?.message||"Projects unavailable");
                const rows=list<Project>(result.data);all.push(...rows);
                if(rows.length<100)break;
                if(page===100)throw Error("Project listing limit reached");
            }
            if(active){setProjects(all);setProject(all[0]?.id||"");}
        })().catch(e=>{if(active)setError(e instanceof Error?e.message:"Projects unavailable");});
        return()=>{active=false;};
        // eslint-disable-next-line react-hooks/exhaustive-deps
    },[user?.access_token,user?.userId]);
    useEffect(()=>{
        let active=true;setJobs([]);setJob("");reset();
        if(project&&user?.access_token)void getAllJobs(user,project).then(result=>{
            if(!result.ok)throw Error(result.error?.message||"Jobs unavailable");
            const rows=list<Job>(result.data);if(active){setJobs(rows);setJob(rows[0]?.id||"");}
        }).catch(e=>{if(active)setError(e instanceof Error?e.message:"Jobs unavailable");});
        return()=>{active=false;};
        // eslint-disable-next-line react-hooks/exhaustive-deps
    },[project,user?.access_token]);
    async function run(action:"preview"|"save"|"download"){
        if(!user?.access_token||!project||busy)return;
        setBusy(true);setError("");
        try{
            if(action==="preview"){
                reset();
                const spec=JSON.parse(text);
                const result=await assetRequest(user.access_token,"cad/layouts/preview","POST",{project_id:project,spec});
                const data=await result.json() as {geometry:Geometry;requires_confirmation:boolean};
                if(!data.requires_confirmation||!data.geometry?.requires_professional_review||!data.geometry.spec_sha256)throw Error("Missing validated specification");
                setPreview(data.geometry);
            }else if(action==="save"){
                if(!preview||!job)throw Error("Preview the current layout and select a job first");
                const result=await assetRequest(user.access_token,"cad/layouts","POST",{project_id:project,job_id:job,spec:preview.spec,expected_spec_sha256:preview.spec_sha256});
                const data=await result.json() as {file?:{id:string};geometry?:Geometry};
                if(!data.file?.id||data.geometry?.spec_sha256!==preview.spec_sha256)throw Error("Server did not confirm the saved layout");
                setFile(data.file.id);setDownload("");
            }else{
                if(!file)throw Error("No saved file");
                const result=await getFileSignedUrl(user,file);
                if(!result.ok)throw Error(result.error?.message||"Private drawing unavailable");
                const info=result.data as unknown as {signed_url?:string};
                const uri=new URL(info.signed_url||"");
                const loopback=(host:string)=>host==="localhost"||host==="127.0.0.1";
                const configured=process.env.NEXT_PUBLIC_SUPABASE_URL;
                const localQA=uri.protocol==="http:"&&loopback(window.location.hostname)&&loopback(uri.hostname)&&!!configured&&new URL(configured).origin===uri.origin;
                if(uri.username||uri.password||(uri.protocol!=="https:"&&!localQA))throw Error("Unsafe download URL");
                setDownload(uri.toString());
            }
        }catch(e){setError(e instanceof Error?e.message:"Layout operation failed");}
        finally{setBusy(false);}
    }
    const maxX=preview?Math.max(...preview.rooms.map(r=>r.x_m+r.exterior_width_m)):1;
    const maxY=preview?Math.max(...preview.rooms.map(r=>r.y_m+r.exterior_length_m)):1;
    return <main className="flex-1 overflow-y-auto p-6 text-white"><div className="max-w-5xl space-y-4">
        <Link href="/workspace/cad" className="text-emerald-300 underline">Back to CAD Room</Link>
        <h1 className="text-2xl font-semibold">Native multi-room CAD</h1>
        <p className="text-sm text-slate-300">Create a real editable DXF from explicitly positioned rectangular rooms. No paid AI or raster tracing.</p>
        <p className="rounded border border-amber-400/40 p-3 text-sm text-amber-200">Concept only. Adjacent rooms retain their combined wall thickness, shared doors must match, and professional review is required. Positions and measurements are never inferred.</p>
        {error&&<p role="alert" className="text-red-300">{error}</p>}
        {!user?.access_token?<p>Sign in to generate CAD.</p>:<section className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
                <label>Project<select aria-label="Layout project" value={project} disabled={busy} onChange={e=>{setProject(e.target.value);reset();}} className="block w-full rounded bg-slate-900 p-2">{projects.length===0&&<option value="">No projects</option>}{projects.map(p=><option value={p.id} key={p.id}>{p.input_text||p.id}</option>)}</select></label>
                <label>Job<select aria-label="Layout job" value={job} disabled={busy} onChange={e=>{setJob(e.target.value);setFile("");setDownload("");}} className="block w-full rounded bg-slate-900 p-2">{jobs.length===0&&<option value="">No jobs</option>}{jobs.map(j=><option value={j.id} key={j.id}>{j.id.slice(0,8)}</option>)}</select></label>
            </div>
            {!job&&<p className="text-sm">Create a project job under <Link href="/workspace/imports" className="underline">Imports</Link> before saving.</p>}
            <button type="button" disabled={busy} onClick={()=>{setText(JSON.stringify(example,null,2));reset();}} className="rounded border border-white/20 p-2">Load explicit two-room example</button>
            <label htmlFor="layout-spec" className="block text-sm">Layout specification (JSON; metres)</label>
            <textarea id="layout-spec" rows={18} maxLength={50000} value={text} disabled={busy} onChange={e=>{setText(e.target.value);reset();}} className="w-full rounded border border-white/20 bg-slate-950 p-3 font-mono text-sm"/>
            <button type="button" disabled={!project||!text.trim()||busy} onClick={()=>void run("preview")} className="rounded bg-emerald-300 px-4 py-2 font-semibold text-black disabled:opacity-40">Validate and preview layout</button>
        </section>}
        {preview&&<section className="space-y-3 rounded border border-white/20 p-4">
            <h2 className="text-lg font-semibold">Validated room envelopes</h2>
            <p>{preview.room_count} rooms · {preview.interior_clear_area_m2} m² total interior clear area</p>
            <svg aria-label="Measured room envelope schematic" role="img" viewBox={`-0.5 -0.5 ${maxX+1} ${maxY+1}`} className="w-full max-h-96 rounded bg-white">
                {preview.rooms.map(r=><g key={r.room_name}><rect x={r.x_m} y={maxY-r.y_m-r.exterior_length_m} width={r.exterior_width_m} height={r.exterior_length_m} fill="#e2e8f0" stroke="#334155" strokeWidth=".035"/><text x={r.x_m+r.exterior_width_m/2} y={maxY-r.y_m-r.exterior_length_m/2} fontSize=".16" textAnchor="middle" fill="#0f172a">{r.room_name}</text></g>)}
            </svg>
            <p className="text-xs text-slate-300">Envelope schematic only; the saved DXF contains the actual wall and opening entities and dimensions.</p>
            {preview.adjacencies.map((a,i)=><p key={i} className="text-sm">{a.room_a} / {a.room_b}: {a.paired_door_count} matching shared doors; combined wall thickness {a.combined_wall_thickness_m} m.</p>)}
            <p className="text-sm text-amber-200">{preview.limitations}</p>
            <button type="button" disabled={!job||busy||!!file} onClick={()=>void run("save")} className="rounded bg-emerald-300 px-4 py-2 font-semibold text-black disabled:opacity-40">Confirm and save native layout DXF</button>
        </section>}
        {file&&<section className="space-y-2"><h2 role="status" className="text-emerald-300 font-semibold">Saved native layout</h2><button disabled={busy} type="button" onClick={()=>void run("download")} className="underline">Get authenticated layout download</button>{download&&<p><a href={download} download className="text-emerald-300 underline">Download saved layout DXF</a></p>}</section>}
    </div></main>;
}
