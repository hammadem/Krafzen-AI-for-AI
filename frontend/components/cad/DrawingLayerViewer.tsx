"use client";

import {useEffect,useState} from "react";
import Link from "next/link";
import {useAuth} from "@/context/AuthContext";
import {getProjectFiles} from "@/lib/api/api";
import {getApiBaseUrl} from "@/lib/api/utils";

type Source={id:string;name?:string;version?:number;file_type:string};
type Point=[number,number];
type Shape=({kind:"poly";points:Point[];closed:boolean}|{kind:"circle";center:Point;radius:number}|{kind:"text";point:Point;height:number;rotation:number;text:string}) & {handle?:string;entity_type?:string};
type EditAction="move"|"copy"|"delete"|"layer"|"add_line"|"add_circle";
type Operation=Record<string,string|number>;
type Layer={name:string;counts:Record<string,number>;visible_count:number;omitted_count:number;shapes:Shape[]};
type Drawing={file_id:string;version:number;source_sha256:string;insunits:number;entity_count:number;bounds:[number,number,number,number];layers:Layer[];limitations:string};
const units:Record<number,string>={0:"Unspecified",1:"Inches",2:"Feet",4:"Millimetres",5:"Centimetres",6:"Metres"};
const colors=["#66e4cf","#93c5fd","#fbbf24","#f9a8d4","#c4b5fd","#fdba74","#a3e635"];

export default function DrawingLayerViewer({projectId,preferredFileId}:{projectId:string;preferredFileId?:string}){
    const {user}=useAuth();
    const [files,setFiles]=useState<Source[]>([]),[selected,setSelected]=useState("");
    const [drawing,setDrawing]=useState<Drawing|null>(null),[hidden,setHidden]=useState<string[]>([]);
    const [zoom,setZoom]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState("");
    const [entity,setEntity]=useState(""),[action,setAction]=useState<EditAction>("move"),[values,setValues]=useState<Record<string,string>>({}),[editBusy,setEditBusy]=useState(false);
    const [editPreview,setEditPreview]=useState<{drawing:Drawing;digest:string;operation:Operation}|null>(null),[revisionNotice,setRevisionNotice]=useState("");
    useEffect(()=>{
        if(!user?.access_token||!projectId)return;
        let live=true;setFiles([]);setSelected("");setDrawing(null);setError("");
        void getProjectFiles(user,projectId).then(r=>{
            if(!r.ok)throw Error(r.error?.message||"Cannot load drawings");
            if(!live)return;
            const found=(Array.isArray(r.data)?r.data as unknown as Source[]:[]).filter(f=>f.file_type?.toLowerCase()==="dxf");
            setFiles(found);setSelected(found.some(f=>f.id===preferredFileId)?preferredFileId!:found.length===1?found[0].id:"");
        }).catch(e=>{if(live)setError(e instanceof Error?e.message:"Cannot load drawings");});
        return()=>{live=false;};
    },[user?.access_token,projectId,preferredFileId]);
    useEffect(()=>{
        setDrawing(null);setHidden([]);setZoom(1);setBusy(false);setError("");setEntity("");setEditPreview(null);setValues({});
        if(!selected||!user?.access_token)return;
        const controller=new AbortController();setBusy(true);
        void fetch(getApiBaseUrl().replace(/\/$/,"")+"/api/v1/reviews/files/"+encodeURIComponent(selected)+"/layers",{
            headers:{Authorization:"Bearer "+user.access_token,apikey:process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY||""},
            signal:controller.signal,cache:"no-store"
        }).then(async r=>{
            if(!r.ok)throw Error("Drawing inspection unavailable (HTTP "+r.status+")");
            const d=await r.json() as Drawing;
            if(d.file_id!==selected||!Array.isArray(d.layers)||!Array.isArray(d.bounds)||d.bounds.length!==4||!d.bounds.every(Number.isFinite))throw Error("Invalid source drawing response");
            if(!controller.signal.aborted)setDrawing(d);
        }).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:"Cannot inspect drawing");}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
        return()=>controller.abort();
    },[selected,user?.access_token]);
    const selectedShape=drawing?.layers.flatMap(l=>l.shapes.map(s=>({shape:s,layer:l.name}))).find(s=>s.shape.handle===entity);
    const selectEntity=(handle?:string)=>{if(!handle||editBusy||editPreview)return;setEntity(handle);setValues({});};
    const setValue=(key:string,value:string)=>{setValues(v=>({...v,[key]:value}));setEditPreview(null);};
    const fields=action==="move"||action==="copy"?[["dx","X displacement"],["dy","Y displacement"]]:action==="add_line"?[["x1","Start X"],["y1","Start Y"],["x2","End X"],["y2","End Y"]]:action==="add_circle"?[["x1","Centre X"],["y1","Centre Y"],["radius","Radius"]]:[];
    const requiresEntity=!action.startsWith("add_"),requiresLayer=action==="layer"||action.startsWith("add_");
    async function edit(save:boolean){
        if(!drawing||!user?.access_token||editBusy)return;
        setEditBusy(true);setError("");setRevisionNotice("");
        try{
            let operation:Operation={action};
            if(requiresEntity){if(!selectedShape||!entity)throw Error("Select a visible entity first");operation.handle=entity;}
            for(const [key,label] of fields){const value=values[key];if(value===undefined||!value.trim()||!Number.isFinite(Number(value)))throw Error("Enter "+label+" in drawing units");operation[key]=Number(value);}
            if(requiresLayer){if(!values.layer?.trim())throw Error("Enter a layer name");operation.layer=values.layer.trim();}
            if(save&&!editPreview)throw Error("Preview the current edit first");
            if(save)operation=editPreview!.operation;
            const response=await fetch(getApiBaseUrl().replace(/\/$/,"")+"/api/v1/reviews/files/"+encodeURIComponent(selected)+"/entity-edit"+(save?"":"/preview"),{
                method:"POST",headers:{Authorization:"Bearer "+user.access_token,"Content-Type":"application/json",apikey:process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY||""},
                body:JSON.stringify({source_sha256:drawing.source_sha256,operation,...(save?{expected_edit_sha256:editPreview!.digest}:{})})
            });
            const data=await response.json();
            if(!response.ok)throw Error(typeof data.detail==="string"?data.detail:"CAD edit failed");
            if(!save){
                if(data.file_id!==selected||!data.requires_confirmation||!data.edit_sha256||!Array.isArray(data.drawing?.layers))throw Error("Invalid edit preview");
                setEditPreview({drawing:{...data.drawing,file_id:selected,version:drawing.version},digest:data.edit_sha256,operation});
            }else{
                if(!data.file?.id||data.geometry?.parent_file_id!==selected)throw Error("Revision was not confirmed");
                setFiles(old=>[data.file,...old]);setSelected(data.file.id);setRevisionNotice("Drawing revision saved. Original retained.");setEditPreview(null);
            }
        }catch(e){setError(e instanceof Error?e.message:"Drawing edit failed");}
        finally{setEditBusy(false);}
    }
    const displayed=editPreview?.drawing||drawing;
    const bounds=displayed?.bounds||[0,0,1,1];
    const w=(bounds[2]-bounds[0])/zoom,h=(bounds[3]-bounds[1])/zoom;
    const cx=(bounds[2]+bounds[0])/2,cy=(bounds[3]+bounds[1])/2;
    const active=displayed?.layers.filter(l=>!hidden.includes(l.name))||[];
    const stroke=Math.max(w,h)/450;
    return <section className="rounded-xl border border-white/10 p-4 space-y-3" aria-label="Native drawing inspection">
        <h2 className="text-lg font-semibold">Drawing canvas and layers</h2>
        <label className="block text-sm">Open saved drawing<select aria-label="Inspect drawing" value={selected} disabled={editBusy} onChange={e=>{setSelected(e.target.value);setRevisionNotice("");}} className="block w-full rounded bg-slate-900 border border-white/20 p-2 mt-1">
            <option value="">{files.length?"Choose a drawing":"No saved DXF drawings"}</option>
            {files.map(f=><option key={f.id} value={f.id}>{f.name||"Untitled drawing"} · v{f.version||1}</option>)}
        </select></label>
        {revisionNotice&&<p role="status" className="text-emerald-300">{revisionNotice}</p>}
        {busy&&<p role="status">Reading source CAD geometry…</p>}
        {error&&<p role="alert" className="text-red-300">{error}</p>}
        {drawing&&<>
            <p className="text-sm text-slate-300">{drawing.entity_count} entities · {drawing.layers.length} populated layers · {units[drawing.insunits]||("DXF unit code "+drawing.insunits)}</p>
            <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_240px]">
                <div className="min-w-0">
                    <div className="flex gap-3 mb-2 text-sm">
                        <button type="button" disabled={zoom>=8} onClick={()=>setZoom(z=>Math.min(8,z*1.25))} className="underline disabled:opacity-40">Zoom in</button>
                        <button type="button" disabled={zoom<=1} onClick={()=>setZoom(z=>Math.max(1,z/1.25))} className="underline disabled:opacity-40">Zoom out</button>
                        <button type="button" onClick={()=>setZoom(1)} className="underline">Fit drawing</button>
                    </div>
                    <svg role="img" aria-label="Native CAD layer viewport" viewBox={`${cx-w/2} ${-cy-h/2} ${w} ${h}`} className="w-full h-[420px] bg-[#081522] rounded border border-white/15">
                        {active.map(l=>{const color=colors[(displayed?.layers.indexOf(l)||0)%colors.length];return <g key={l.name} stroke={color} fill="none" strokeWidth={stroke}>
                            {l.shapes.map((s,i)=><g key={s.handle||i} data-entity-handle={s.handle} stroke={s.handle===entity?"#ffffff":color} strokeWidth={s.handle===entity?stroke*2:stroke} onClick={()=>selectEntity(s.handle)} className={s.handle&&!editPreview?"cursor-crosshair":""}>
                            {s.kind==="poly"?(s.closed?<polygon points={s.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>:<polyline points={s.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>):s.kind==="circle"?<circle cx={s.center[0]} cy={-s.center[1]} r={s.radius}/>:<text x={s.point[0]} y={-s.point[1]} fontSize={s.height} transform={`rotate(${-s.rotation} ${s.point[0]} ${-s.point[1]})`} stroke="none" fill={s.handle===entity?"#ffffff":color}>{s.text}</text>}
                            </g>)}
                        </g>;})}
                    </svg>
                </div>
                <div className="space-y-2 rounded bg-white/5 p-3 max-h-[460px] overflow-y-auto">
                    <h3 className="font-semibold text-sm">Layers</h3>
                    <div className="flex gap-3 text-xs"><button type="button" onClick={()=>setHidden([])} className="underline">Show all</button><button type="button" onClick={()=>setHidden((displayed?.layers||[]).map(l=>l.name))} className="underline">Hide all</button></div>
                    {(displayed?.layers||[]).map((l,i)=><div key={l.name} className="border-b border-white/10 pb-2"><label className="flex gap-2 items-center text-sm break-all"><input type="checkbox" checked={!hidden.includes(l.name)} onChange={e=>{const checked=e.currentTarget.checked;setHidden(old=>checked?old.filter(n=>n!==l.name):[...old,l.name]);}}/><span style={{color:colors[i%colors.length]}}>{l.name}</span></label><p className="text-xs text-slate-400">{l.visible_count} drawn · {l.omitted_count} omitted</p><p className="text-xs text-slate-400">{Object.entries(l.counts).map(([k,v])=>k+" "+v).join(" · ")}</p></div>)}
                </div>
            </div>
            {editPreview&&<p role="status" className="text-amber-200">Preview only — original drawing unchanged.</p>}
            <section aria-label="Entity editing" className="rounded border border-white/15 p-3 space-y-2">
                <h3 className="text-sm font-semibold">Edit drawing geometry</h3>
                <p className="text-xs text-slate-400">Select geometry on the canvas or choose an entity below. All coordinates use the original DXF units. Editing creates a new drawing revision and invalidates any previous parametric specification; review dimensions and openings after editing.</p>
                <label className="block text-sm">Selected entity<select aria-label="Selected entity" value={entity} disabled={editBusy||!!editPreview} onChange={e=>selectEntity(e.target.value)} className="block w-full rounded bg-slate-900 p-2"><option value="">Choose visible entity</option>{drawing.layers.flatMap(l=>l.shapes.filter(s=>s.handle).map(s=><option key={s.handle} value={s.handle}>{s.entity_type||s.kind} · {l.name} · {s.handle}</option>))}</select></label>
                <label className="block text-sm">Edit action<select aria-label="Edit action" disabled={editBusy||!!editPreview} value={action} onChange={e=>{setAction(e.target.value as EditAction);setValues({});}} className="block w-full rounded bg-slate-900 p-2">{([["move","Move"],["copy","Copy"],["delete","Delete"],["layer","Change layer"],["add_line","Draw line"],["add_circle","Draw circle"]] as const).map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></label>
                <div className="grid grid-cols-2 gap-2">{fields.map(([key,label])=><label key={key} className="text-xs">{label}<input type="number" step="any" disabled={editBusy||!!editPreview} value={values[key]||""} onChange={e=>setValue(key,e.target.value)} className="block w-full rounded bg-slate-900 p-2"/></label>)}
                {requiresLayer&&<label className="text-xs">Layer name<input value={values.layer||""} disabled={editBusy||!!editPreview} onChange={e=>setValue("layer",e.target.value)} className="block w-full rounded bg-slate-900 p-2"/></label>}</div>
                {!editPreview?<button type="button" disabled={editBusy||(requiresEntity&&!selectedShape)} onClick={()=>void edit(false)} className="rounded border border-emerald-300 px-3 py-2 disabled:opacity-40">Preview geometry edit</button>:<div className="flex gap-2"><button type="button" disabled={editBusy} onClick={()=>void edit(true)} className="rounded bg-emerald-300 text-slate-950 px-3 py-2">Confirm and save drawing revision</button><button type="button" disabled={editBusy} onClick={()=>setEditPreview(null)} className="underline">Cancel edit</button></div>}
            </section>
            <p className="text-xs text-amber-200">{drawing.limitations}</p>
            <div className="flex gap-4 text-sm"><Link className="underline" href={"/workspace/reviews?project="+encodeURIComponent(projectId)+"&file="+encodeURIComponent(selected)}>Review drawing</Link><Link className="underline" href={"/workspace/exports?project="+encodeURIComponent(projectId)+"&file="+encodeURIComponent(selected)}>Export drawing</Link></div>
        </>}
    </section>;
}
