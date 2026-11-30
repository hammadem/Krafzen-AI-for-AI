"use client";

import {useEffect,useState,useRef} from "react";
import Link from "next/link";
import {useAuth} from "@/context/AuthContext";
import {assetRequest} from "@/lib/api/personalAssets";
import {getAllProjects,getFileSignedUrl,getProjectFiles} from "@/lib/api/api";

type Project={id:string;title?:string|null;input_text?:string|null};
type Room={room_name:string;x_m:number;y_m:number;exterior_width_m:number;exterior_length_m:number;interior_clear_area_m2:number};
type Geometry={spec:unknown;spec_sha256:string;room_count:number;rooms:Room[];adjacencies:{room_a:string;room_b:string;paired_door_count:number;combined_wall_thickness_m:number}[];interior_clear_area_m2:number;requires_professional_review:boolean;limitations:string};
type LayoutInput={name:string;rooms:{room_name:string;x_m:number;y_m:number;exterior_width_m:number;exterior_length_m:number;wall_thickness_m:number;openings:{kind:string;side:string;offset_m:number;clear_width_m:number}[]}[]};
type Source={id:string;name?:string;version?:number;import_metadata?:{generation_method?:string;source_sha256?:string}};
type LayoutSource={file_id:string;project_id:string;version:number;source_sha256:string;spec:LayoutInput};
type OpeningInput={kind:string;side:string;offset_m:string;clear_width_m:string};
type RoomInput={room_name:string;x_m:string;y_m:string;exterior_width_m:string;exterior_length_m:string;wall_thickness_m:string;openings:OpeningInput[]};
const blankRoom=():RoomInput=>({room_name:"",x_m:"",y_m:"",exterior_width_m:"",exterior_length_m:"",wall_thickness_m:"",openings:[]});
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
    const [project,setProject]=useState("");
    const [name,setName]=useState("");
    const [rooms,setRooms]=useState<RoomInput[]>(()=>[blankRoom(),blankRoom()]);
    const [preview,setPreview]=useState<Geometry|null>(null);
    const [file,setFile]=useState("");
    const [download,setDownload]=useState("");
    const [busy,setBusy]=useState(false);
    const [error,setError]=useState("");
    const [sources,setSources]=useState<Source[]>([]),[chosen,setChosen]=useState("");
    const [parent,setParent]=useState<LayoutSource|null>(null),[sourceHash,setSourceHash]=useState("");
    const [brief,setBrief]=useState(""),[height,setHeight]=useState(""),[ifcFile,setIfcFile]=useState("");
    const [activeRoom,setActiveRoom]=useState(0);
    const [walls,setWalls]=useState(false),[doorHeight,setDoorHeight]=useState(""),[windowHeight,setWindowHeight]=useState(""),[windowSill,setWindowSill]=useState("");
    const [envelopeWidth,setEnvelopeWidth]=useState(""),[envelopeLength,setEnvelopeLength]=useState(""),[gap,setGap]=useState(""),[rotate,setRotate]=useState(false),[placementNotice,setPlacementNotice]=useState("");
    const drag=useRef<{index:number;startX:number;startY:number;x:number;y:number;scaleX:number;scaleY:number}|null>(null);
    const reset=()=>{setPreview(null);setFile("");setDownload("");setIfcFile("");setSourceHash("");};
    const changeRoom=(i:number,patch:Partial<RoomInput>)=>{setRooms(old=>old.map((r,j)=>j===i?{...r,...patch}:r));reset();};
    const changeOpening=(i:number,j:number,patch:Partial<OpeningInput>)=>{setRooms(old=>old.map((r,k)=>k===i?{...r,openings:r.openings.map((o,l)=>l===j?{...o,...patch}:o)}:r));reset();};
    const numeric=(value:string,label:string)=>{if(!value.trim()||!Number.isFinite(Number(value)))throw Error("Enter "+label+" in metres.");return Number(value);};
    const loadSpec=(spec:LayoutInput)=>{setName(spec.name);setRooms(spec.rooms.map(r=>({room_name:r.room_name,x_m:String(r.x_m),y_m:String(r.y_m),exterior_width_m:String(r.exterior_width_m),exterior_length_m:String(r.exterior_length_m),wall_thickness_m:String(r.wall_thickness_m),openings:r.openings.map(o=>({kind:o.kind,side:o.side,offset_m:String(o.offset_m),clear_width_m:String(o.clear_width_m)}))})));setActiveRoom(0);reset();};
    const loadExample=()=>{setParent(null);loadSpec(example);};
    useEffect(()=>{
        setSources([]);setChosen("");setParent(null);reset();
        if(!user?.access_token||!project)return;
        let active=true;
        void getProjectFiles(user,project).then(r=>{
            if(!r.ok)throw Error(r.error?.message||"Cannot load layouts");
            if(active)setSources(list<Source>(r.data).filter(f=>f.import_metadata?.generation_method==="parametric_layout_v1"));
        }).catch(e=>{if(active)setError(e instanceof Error?e.message:"Cannot load layouts");});
        return()=>{active=false;};
    },[project,user?.access_token]);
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
            if(active){setProjects(all);const requested=new URLSearchParams(window.location.search).get("project");setProject(all.some(p=>p.id===requested)?requested!:all.length===1?all[0].id:"");}
        })().catch(e=>{if(active)setError(e instanceof Error?e.message:"Projects unavailable");});
        return()=>{active=false;};
        // eslint-disable-next-line react-hooks/exhaustive-deps
    },[user?.access_token,user?.userId]);
    async function run(action:"preview"|"save"|"download"|"load"|"interpret"|"ifc"|"arrange"){
        if(!user?.access_token||!project||busy)return;
        setBusy(true);setError("");
        try{
            if(action==="load"){
                if(!chosen)throw Error("Choose a saved layout.");
                const result=await assetRequest(user.access_token,"cad/layouts/"+encodeURIComponent(chosen)+"/spec");
                const data=await result.json() as LayoutSource;
                if(data.file_id!==chosen||data.project_id!==project||!data.source_sha256||!Array.isArray(data.spec?.rooms))throw Error("Invalid layout source");
                loadSpec(data.spec);setParent(data);
            }else if(action==="interpret"){
                if(!brief.trim())throw Error("Enter a measured building brief.");
                const result=await assetRequest(user.access_token,"cad/layouts/interpret","POST",{project_id:project,command:brief.trim()});
                const data=await result.json() as {geometry:Geometry;requires_confirmation:boolean};
                if(!data.requires_confirmation||!data.geometry?.spec_sha256)throw Error("Invalid layout interpretation");
                loadSpec(data.geometry.spec as LayoutInput);setParent(null);
            }else if(action==="arrange"){
                if(!name.trim())throw Error("Enter a drawing name.");
                if(rooms.some(r=>r.openings.length))throw Error("Automatic placement does not move openings; remove them or use manual placement.");
                const spec={name:name.trim(),envelope_width_m:numeric(envelopeWidth,"envelope width"),envelope_length_m:numeric(envelopeLength,"envelope length"),gap_m:numeric(gap,"minimum room gap"),allow_rotation:rotate,
                    rooms:rooms.map((r,i)=>{if(!r.room_name.trim())throw Error("Name room "+(i+1));return {room_name:r.room_name.trim(),exterior_width_m:numeric(r.exterior_width_m,"room width"),exterior_length_m:numeric(r.exterior_length_m,"room length"),wall_thickness_m:numeric(r.wall_thickness_m,"wall thickness")};})};
                const response=await assetRequest(user.access_token,"cad/layouts/arrange","POST",{project_id:project,spec});
                const data=await response.json() as {geometry:Geometry;requires_confirmation:boolean;placement:{limitations:string;rotated_rooms:string[]}};
                if(!data.requires_confirmation||!data.geometry?.spec_sha256)throw Error("Arrangement unavailable");
                loadSpec(data.geometry.spec as LayoutInput);
                setPlacementNotice(data.placement.limitations+(data.placement.rotated_rooms.length?" Rotated rooms: "+data.placement.rotated_rooms.join(", "):""));
            }else if(action==="ifc"){
                const src=file||parent?.file_id,hash=sourceHash||parent?.source_sha256;
                if(!src||!hash)throw Error("Save the layout first.");
                const clearHeight=numeric(height,"clear space height");
                const result=await assetRequest(user.access_token,"cad/layouts/"+encodeURIComponent(src)+"/space-ifc","POST",{expected_source_sha256:hash,clear_height_m:clearHeight,...(walls?{wall_options:{...(doorHeight.trim()?{door_height_m:numeric(doorHeight,"door height")}:{}) ,...(windowHeight.trim()?{window_height_m:numeric(windowHeight,"window height")}:{}) ,...(windowSill.trim()?{window_sill_m:numeric(windowSill,"window sill")}:{})}}:{})});
                const data=await result.json() as {file?:{id:string};geometry?:{space_count:number}};
                if(!data.file?.id||!data.geometry?.space_count)throw Error("IFC model not confirmed");
                setIfcFile(data.file.id);
            }else if(action==="preview"){
                reset();
                if(!name.trim())throw Error("Enter a drawing name.");
                const spec={name:name.trim(),rooms:rooms.map((r,i)=>{if(!r.room_name.trim())throw Error("Name room "+(i+1)+".");return {room_name:r.room_name.trim(),x_m:numeric(r.x_m,"room "+(i+1)+" X position"),y_m:numeric(r.y_m,"room "+(i+1)+" Y position"),exterior_width_m:numeric(r.exterior_width_m,"room width"),exterior_length_m:numeric(r.exterior_length_m,"room length"),wall_thickness_m:numeric(r.wall_thickness_m,"wall thickness"),openings:r.openings.map(o=>({kind:o.kind,side:o.side,offset_m:numeric(o.offset_m,"opening offset"),clear_width_m:numeric(o.clear_width_m,"opening width")}))};})};
                const result=await assetRequest(user.access_token,"cad/layouts/preview","POST",{project_id:project,spec});
                const data=await result.json() as {geometry:Geometry;requires_confirmation:boolean};
                if(!data.requires_confirmation||!data.geometry?.requires_professional_review||!data.geometry.spec_sha256)throw Error("Missing validated specification");
                setPreview(data.geometry);
            }else if(action==="save"){
                if(!preview)throw Error("Preview the current layout first");
                const result=await assetRequest(user.access_token,"cad/layouts","POST",{project_id:project,spec:preview.spec,expected_spec_sha256:preview.spec_sha256,...(parent?{parent_file_id:parent.file_id,expected_parent_sha256:parent.source_sha256}:{})});
                const data=await result.json() as {file?:Source;geometry?:Geometry&{source_sha256?:string}};
                if(!data.file?.id||data.geometry?.spec_sha256!==preview.spec_sha256)throw Error("Server did not confirm the saved layout");
                setFile(data.file.id);setSources(old=>[data.file!,...old.filter(f=>f.id!==data.file!.id)]);setChosen(data.file.id);setSourceHash(data.geometry.source_sha256||"");setDownload("");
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
    const validRooms=rooms.map((r,index)=>({index,name:r.room_name||"Room "+(index+1),x:Number(r.x_m),y:Number(r.y_m),w:Number(r.exterior_width_m),h:Number(r.exterior_length_m),valid:[r.x_m,r.y_m,r.exterior_width_m,r.exterior_length_m].every(v=>v.trim()!==""&&Number.isFinite(Number(v)))})).filter(r=>r.valid&&r.x>=0&&r.y>=0&&r.w>0&&r.h>0&&r.x+r.w<=100&&r.y+r.h<=100);
    const draftX=Math.max(10,...validRooms.map(r=>r.x+r.w+1)),draftY=Math.max(10,...validRooms.map(r=>r.y+r.h+1));
    const maxX=preview?Math.max(...preview.rooms.map(r=>r.x_m+r.exterior_width_m)):1;
    const maxY=preview?Math.max(...preview.rooms.map(r=>r.y_m+r.exterior_length_m)):1;
    return <main className="flex-1 overflow-y-auto p-6 text-white"><div className="max-w-5xl space-y-4">
        <Link href={"/workspace/cad"+(project?"?project="+encodeURIComponent(project):"")} className="text-emerald-300 underline">Back to CAD Room</Link>
        <h1 className="text-2xl font-semibold">Native multi-room CAD</h1>
        <p className="text-sm text-slate-300">Create a real editable DXF from explicitly positioned rectangular rooms. No paid AI or raster tracing.</p>
        <p className="rounded border border-amber-400/40 p-3 text-sm text-amber-200">Concept only. Adjacent rooms retain their combined wall thickness, shared doors must match, and professional review is required. Positions and measurements are never inferred.</p>
        {error&&<p role="alert" className="text-red-300">{error}</p>}
        {!user?.access_token?<p>Sign in to generate CAD.</p>:<section className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
                <label>Project<select aria-label="Layout project" value={project} disabled={busy} onChange={e=>{if(e.target.value!==project){setProject(e.target.value);reset();}}} className="block w-full rounded bg-slate-900 p-2"><option value="">{projects.length?"Choose a project":"No projects"}</option>{projects.map(p=><option value={p.id} key={p.id}>{p.title||p.input_text||"Untitled project"}</option>)}</select></label>
            </div>
            <div className="flex flex-wrap items-center gap-3">
                <button type="button" disabled={busy} onClick={loadExample} className="rounded border border-white/20 p-2">Load explicit two-room example</button>
                <span className="text-xs text-slate-400">Optional sample; edit every measurement before saving.</span>
            </div>
            <div className="rounded border border-white/20 p-3 space-y-2">
                <label className="block text-sm">Reopen saved layout<select aria-label="Saved layout" value={chosen} disabled={busy} onChange={e=>setChosen(e.target.value)} className="block w-full rounded bg-slate-900 p-2"><option value="">Choose layout</option>{sources.map(f=><option key={f.id} value={f.id}>{f.name||"Untitled layout"} · v{f.version||1}</option>)}</select></label>
                <button type="button" disabled={busy||!chosen} onClick={()=>void run("load")} className="underline disabled:opacity-40">Open for revision</button>
                {parent&&<p className="text-sm text-emerald-300">Editing a copy of version {parent.version}. Original retained when saved.</p>}
            </div>
            <details className="rounded border border-white/20 p-3"><summary className="text-sm font-semibold">Describe measured rooms (optional)</summary>
                <p className="text-xs text-slate-400 mt-2">Give each room its location, width, length and wall thickness with explicit units. All clauses are validated.</p>
                <textarea aria-label="Measured layout brief" rows={4} maxLength={8000} value={brief} disabled={busy} onChange={e=>setBrief(e.target.value)} placeholder="layout Office; room Reception at x 0 m y 0 m width 5 m length 4 m wall 200 mm; room Meeting at x 5 m y 0 m width 4 m length 4 m wall 200 mm" className="block w-full rounded bg-slate-900 p-2 mt-2"/>
                <button type="button" disabled={busy||!project||!brief.trim()} onClick={()=>void run("interpret")} className="mt-2 underline disabled:opacity-40">Fill layout from measured brief</button>
            </details>
            <details className="rounded border border-white/20 p-3"><summary className="text-sm font-semibold">Arrange measured rooms automatically</summary>
                <p className="mt-2 text-xs text-slate-300">Enter the room names, dimensions and wall thicknesses below (positions can be blank). Set a building envelope and an explicit minimum gap. This suggests feasible positions, not a circulation or code-compliant design.</p>
                <div className="grid grid-cols-2 gap-2 mt-2">{([["Envelope width (m)",envelopeWidth,setEnvelopeWidth],["Envelope length (m)",envelopeLength,setEnvelopeLength],["Minimum room gap (m)",gap,setGap]] as const).map(([label,value,setValue])=><label key={label} className="text-xs">{label}<input type="number" min={0} step="any" value={value} disabled={busy} onChange={e=>setValue(e.target.value)} className="block w-full rounded bg-slate-900 p-2"/></label>)}</div>
                <label className="flex gap-2 text-sm mt-2"><input type="checkbox" checked={rotate} disabled={busy} onChange={e=>setRotate(e.target.checked)}/>Allow 90° room rotation</label>
                <button type="button" disabled={busy||!project} onClick={()=>void run("arrange")} className="mt-2 rounded border border-white/20 p-2 disabled:opacity-40">Suggest room arrangement</button>
                {placementNotice&&<p className="text-xs text-amber-200 mt-2" role="status">{placementNotice}</p>}
            </details>
            <section className="space-y-2 rounded border border-white/20 p-3">
                <h2 className="text-sm font-semibold">Interactive room placement</h2>
                <p className="text-xs text-slate-400">Drag a measured room to reposition it, snapped to 0.1 m. This draft is unvalidated until you select Validate and preview layout.</p>
                <svg aria-label="Editable room placement" role="img" viewBox={`0 0 ${draftX} ${draftY}`} className="w-full h-80 rounded bg-slate-100 touch-none"
                    onPointerMove={e=>{const d=drag.current;if(!d||busy)return;const x=Math.max(0,Math.round((d.x+(e.clientX-d.startX)*d.scaleX)*10)/10),y=Math.max(0,Math.round((d.y-(e.clientY-d.startY)*d.scaleY)*10)/10);changeRoom(d.index,{x_m:String(x),y_m:String(y)});}}
                    onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
                    {validRooms.map(r=><g key={r.index}><rect aria-label={"Move "+r.name} x={r.x} y={draftY-r.y-r.h} width={r.w} height={r.h} fill={activeRoom===r.index?"#99f6e4":"#cbd5e1"} stroke="#334155" strokeWidth=".04" className="cursor-move"
                        onPointerDown={e=>{if(busy)return;const svg=e.currentTarget.ownerSVGElement,ctm=svg?.getScreenCTM();if(!svg||!ctm||!ctm.a||!ctm.d)return;setActiveRoom(r.index);drag.current={index:r.index,startX:e.clientX,startY:e.clientY,x:r.x,y:r.y,scaleX:1/ctm.a,scaleY:1/ctm.d};svg.setPointerCapture(e.pointerId);}}/><text x={r.x+r.w/2} y={draftY-r.y-r.h/2} textAnchor="middle" fontSize=".25" fill="#0f172a" pointerEvents="none">{r.name}</text></g>)}
                </svg>
                <label className="text-sm">Selected room<select aria-label="Selected room" value={activeRoom} onChange={e=>setActiveRoom(Number(e.target.value))} className="ml-2 rounded bg-slate-900 p-1">{rooms.map((r,i)=><option key={i} value={i}>{r.room_name||"Room "+(i+1)}</option>)}</select></label>
                <div className="flex gap-2 flex-wrap">{([["Left",-.1,0],["Right",.1,0],["Down",0,-.1],["Up",0,.1]] as const).map(([label,dx,dy])=><button key={label} type="button" disabled={busy||!validRooms.some(r=>r.index===activeRoom)} onClick={()=>{const r=validRooms.find(v=>v.index===activeRoom);if(r)changeRoom(r.index,{x_m:String(Math.max(0,Math.round((r.x+dx)*10)/10)),y_m:String(Math.max(0,Math.round((r.y+dy)*10)/10))});}} className="rounded border border-white/20 px-2 py-1 text-sm disabled:opacity-40">Move {label.toLowerCase()} 0.1 m</button>)}</div>
            </section>
            <label className="block text-sm">Drawing name<input value={name} maxLength={80} disabled={busy} onChange={e=>{setName(e.target.value);reset();}} className="mt-1 block w-full rounded bg-slate-900 p-2"/></label>
            <p className="text-sm text-slate-400">All dimensions and positions are in metres. X increases to the right; Y increases upwards from the drawing origin. Adjacent rooms must not overlap.</p>
            {rooms.map((r,i)=><fieldset key={i} disabled={busy} className="rounded border border-white/20 p-4 space-y-3">
                <legend className="px-2 text-sm font-semibold">Room {i+1}</legend>
                <div className="flex justify-between"><span className="text-sm">Room dimensions and placement</span><button type="button" disabled={rooms.length<=2||busy} onClick={()=>{setRooms(old=>old.filter((_,j)=>j!==i));reset();}} className="text-red-300 underline disabled:opacity-40">Remove room {i+1}</button></div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <label className="text-sm">Name<input aria-label={"Room "+(i+1)+" name"} maxLength={80} value={r.room_name} onChange={e=>changeRoom(i,{room_name:e.target.value})} className="block w-full rounded bg-slate-900 p-2"/></label>
                    {([["X position","x_m"],["Y position","y_m"],["Exterior width","exterior_width_m"],["Exterior length","exterior_length_m"],["Wall thickness","wall_thickness_m"]] as const).map(([label,key])=><label key={key} className="text-sm">{label} (m)<input aria-label={"Room "+(i+1)+" "+label+" (m)"} type="number" min={0} step="any" value={r[key]} onChange={e=>changeRoom(i,{[key]:e.target.value})} className="block w-full rounded bg-slate-900 p-2"/></label>)}
                </div>
                <div className="space-y-2">
                    {r.openings.map((o,j)=><div key={j} className="grid grid-cols-2 gap-2 rounded bg-white/5 p-3 sm:grid-cols-5">
                        <label className="text-xs">Opening type<select aria-label={"Room "+(i+1)+" opening "+(j+1)+" type"} value={o.kind} onChange={e=>changeOpening(i,j,{kind:e.target.value})} className="block w-full rounded bg-slate-900 p-2"><option value="door">Door</option><option value="window">Window</option></select></label>
                        <label className="text-xs">Wall<select value={o.side} onChange={e=>changeOpening(i,j,{side:e.target.value})} className="block w-full rounded bg-slate-900 p-2">{["north","east","south","west"].map(side=><option key={side}>{side}</option>)}</select></label>
                        <label className="text-xs">Offset (m)<input type="number" min={0} step="any" value={o.offset_m} onChange={e=>changeOpening(i,j,{offset_m:e.target.value})} className="block w-full rounded bg-slate-900 p-2"/></label>
                        <label className="text-xs">Clear width (m)<input type="number" min={0} step="any" value={o.clear_width_m} onChange={e=>changeOpening(i,j,{clear_width_m:e.target.value})} className="block w-full rounded bg-slate-900 p-2"/></label>
                        <button type="button" onClick={()=>changeRoom(i,{openings:r.openings.filter((_,k)=>j!==k)})} className="self-end text-xs text-red-300 underline">Remove opening {j+1}</button>
                    </div>)}
                    <button type="button" disabled={r.openings.length>=20||busy} onClick={()=>changeRoom(i,{openings:[...r.openings,{kind:"door",side:"south",offset_m:"",clear_width_m:""}]})} className="rounded border border-white/20 px-3 py-2 text-sm disabled:opacity-40">Add opening to room {i+1}</button>
                </div>
            </fieldset>)}
            <button type="button" disabled={rooms.length>=12||busy} onClick={()=>{setRooms(old=>[...old,blankRoom()]);reset();}} className="rounded border border-white/20 px-4 py-2 disabled:opacity-40">Add room</button>
            <button type="button" disabled={!project||busy} onClick={()=>void run("preview")} className="ml-2 rounded bg-emerald-300 px-4 py-2 font-semibold text-black disabled:opacity-40">Validate and preview layout</button>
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
            <button type="button" disabled={busy||!!file} onClick={()=>void run("save")} className="rounded bg-emerald-300 px-4 py-2 font-semibold text-black disabled:opacity-40">{parent?"Confirm and save layout revision":"Confirm and save native layout DXF"}</button>
        </section>}
        {(file||parent)&&<section className="rounded border border-white/20 p-3 space-y-2"><h2 className="font-semibold">IFC concept model</h2><p className="text-xs text-slate-300">Export the saved source as measured 3D room volumes, with optional wall solids and opening voids. No door leaves, window frames, structural or MEP assemblies are authored.</p><label className="block text-sm">Clear room height (m)<input type="number" min={1} max={20} step="any" value={height} onChange={e=>setHeight(e.target.value)} className="block rounded bg-slate-900 p-2"/></label><label className="flex gap-2 text-sm"><input type="checkbox" checked={walls} disabled={busy} onChange={e=>setWalls(e.target.checked)}/>Include nonstructural walls of the entered height and measured opening voids</label>{walls&&<div className="grid grid-cols-2 gap-2">{([["Door clear height (m)",doorHeight,setDoorHeight],["Window clear height (m)",windowHeight,setWindowHeight],["Window sill height (m)",windowSill,setWindowSill]] as const).map(([label,value,setValue])=><label key={label} className="text-xs">{label}<input type="number" min={0} step="any" value={value} onChange={e=>setValue(e.target.value)} disabled={busy} className="block w-full rounded bg-slate-900 p-2"/></label>)}</div>}<button type="button" disabled={busy||!height.trim()} onClick={()=>void run("ifc")} className="rounded border border-white/20 p-2 disabled:opacity-40">Create IFC concept model</button>{ifcFile&&<p role="status">IFC model saved. <Link className="underline" href={"/workspace/models?project="+encodeURIComponent(project)+"&file="+encodeURIComponent(ifcFile)}>Open in BIM viewer</Link></p>}</section>}
        {file&&<section className="space-y-2"><h2 role="status" className="text-emerald-300 font-semibold">Saved native layout</h2><button disabled={busy} type="button" onClick={()=>void run("download")} className="underline">Get authenticated layout download</button>{download&&<p><a href={download} download className="text-emerald-300 underline">Download saved layout DXF</a></p>}<p className="flex gap-3"><Link className="underline" href={"/workspace/reviews?project="+encodeURIComponent(project)+"&file="+encodeURIComponent(file)}>Review drawing</Link><Link className="underline" href={"/workspace/exports?project="+encodeURIComponent(project)+"&file="+encodeURIComponent(file)}>Export drawing</Link></p></section>}
    </div></main>;
}
