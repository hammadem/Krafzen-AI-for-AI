"use client";

import {useEffect,useState} from "react";
import Link from "next/link";
import {useAuth} from "@/context/AuthContext";
import {getProjectFiles} from "@/lib/api/api";
import {getApiBaseUrl} from "@/lib/api/utils";

type Source={id:string;name?:string;version?:number;file_type:string};
type Point=[number,number];
type Shape={kind:"poly";points:Point[];closed:boolean}|{kind:"circle";center:Point;radius:number}|{kind:"text";point:Point;height:number;rotation:number;text:string};
type Layer={name:string;counts:Record<string,number>;visible_count:number;omitted_count:number;shapes:Shape[]};
type Drawing={file_id:string;version:number;source_sha256:string;insunits:number;entity_count:number;bounds:[number,number,number,number];layers:Layer[];limitations:string};
const units:Record<number,string>={0:"Unspecified",1:"Inches",2:"Feet",4:"Millimetres",5:"Centimetres",6:"Metres"};
const colors=["#66e4cf","#93c5fd","#fbbf24","#f9a8d4","#c4b5fd","#fdba74","#a3e635"];

export default function DrawingLayerViewer({projectId,preferredFileId}:{projectId:string;preferredFileId?:string}){
    const {user}=useAuth();
    const [files,setFiles]=useState<Source[]>([]),[selected,setSelected]=useState("");
    const [drawing,setDrawing]=useState<Drawing|null>(null),[hidden,setHidden]=useState<string[]>([]);
    const [zoom,setZoom]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState("");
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
        setDrawing(null);setHidden([]);setZoom(1);setBusy(false);setError("");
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
    const bounds=drawing?.bounds||[0,0,1,1];
    const w=(bounds[2]-bounds[0])/zoom,h=(bounds[3]-bounds[1])/zoom;
    const cx=(bounds[2]+bounds[0])/2,cy=(bounds[3]+bounds[1])/2;
    const active=drawing?.layers.filter(l=>!hidden.includes(l.name))||[];
    const stroke=Math.max(w,h)/450;
    return <section className="rounded-xl border border-white/10 p-4 space-y-3" aria-label="Native drawing inspection">
        <h2 className="text-lg font-semibold">Drawing canvas and layers</h2>
        <label className="block text-sm">Open saved drawing<select aria-label="Inspect drawing" value={selected} onChange={e=>setSelected(e.target.value)} className="block w-full rounded bg-slate-900 border border-white/20 p-2 mt-1">
            <option value="">{files.length?"Choose a drawing":"No saved DXF drawings"}</option>
            {files.map(f=><option key={f.id} value={f.id}>{f.name||"Untitled drawing"} · v{f.version||1}</option>)}
        </select></label>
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
                        {active.map(l=>{const color=colors[drawing.layers.indexOf(l)%colors.length];return <g key={l.name} stroke={color} fill="none" strokeWidth={stroke}>
                            {l.shapes.map((s,i)=>s.kind==="poly"?(s.closed?<polygon key={i} points={s.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>:<polyline key={i} points={s.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>):s.kind==="circle"?<circle key={i} cx={s.center[0]} cy={-s.center[1]} r={s.radius}/>:<text key={i} x={s.point[0]} y={-s.point[1]} fontSize={s.height} transform={`rotate(${-s.rotation} ${s.point[0]} ${-s.point[1]})`} stroke="none" fill={color}>{s.text}</text>)}
                        </g>;})}
                    </svg>
                </div>
                <div className="space-y-2 rounded bg-white/5 p-3 max-h-[460px] overflow-y-auto">
                    <h3 className="font-semibold text-sm">Layers</h3>
                    <div className="flex gap-3 text-xs"><button type="button" onClick={()=>setHidden([])} className="underline">Show all</button><button type="button" onClick={()=>setHidden(drawing.layers.map(l=>l.name))} className="underline">Hide all</button></div>
                    {drawing.layers.map((l,i)=><div key={l.name} className="border-b border-white/10 pb-2"><label className="flex gap-2 items-center text-sm break-all"><input type="checkbox" checked={!hidden.includes(l.name)} onChange={e=>{const checked=e.currentTarget.checked;setHidden(old=>checked?old.filter(n=>n!==l.name):[...old,l.name]);}}/><span style={{color:colors[i%colors.length]}}>{l.name}</span></label><p className="text-xs text-slate-400">{l.visible_count} drawn · {l.omitted_count} omitted</p><p className="text-xs text-slate-400">{Object.entries(l.counts).map(([k,v])=>k+" "+v).join(" · ")}</p></div>)}
                </div>
            </div>
            <p className="text-xs text-amber-200">{drawing.limitations}</p>
            <div className="flex gap-4 text-sm"><Link className="underline" href={"/workspace/reviews?project="+encodeURIComponent(projectId)+"&file="+encodeURIComponent(selected)}>Review drawing</Link><Link className="underline" href={"/workspace/exports?project="+encodeURIComponent(projectId)+"&file="+encodeURIComponent(selected)}>Export drawing</Link></div>
        </>}
    </section>;
}
