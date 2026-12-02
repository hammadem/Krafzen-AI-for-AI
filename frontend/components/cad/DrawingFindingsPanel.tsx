"use client";
import {useEffect,useRef,useState} from "react";
import {getApiBaseUrl} from "@/lib/api/utils";
import {createDrawingRedline} from "@/lib/api/api";
type Finding={kind:string;layer:string;handles:string[];x:number;y:number;message:string;recommendation:string;severity:string};
type Inventory={insunits:number;discipline_entity_counts:Record<string,number>;dimension_count:number;dimension_measurement_unavailable_count:number;dimensions:{handle:string;layer:string;measurement:number|null;measurement_unit?:string;measurement_m?:number|null;text_override_present?:boolean;dimension_text?:string}[];notes:{handle:string;layer:string;text:string}[];symbols:{handle:string;layer:string;block_name:string}[];truncated:boolean;limitations:string};
type Report={discipline_inventory?:Inventory;file_id:string;source_sha256:string;file_version:number;checked_line_count:number;unchecked_entity_count:number;dimension_entity_count:number;text_entity_count:number;finding_count:number;findings:Finding[];truncated:boolean;limitations:string};
export default function DrawingFindingsPanel({user,fileId,onSaved}:{user:User|null;fileId:string;onSaved:()=>void}){
 const scope=fileId+":"+(user?.userId||"")+":"+(user?.access_token||"");
 const current=useRef(scope);current.current=scope;
 const [report,setReport]=useState<Report|null>(null),[reportScope,setReportScope]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
 useEffect(()=>{setReport(null);setBusy(false);setError("");},[scope]);
 async function analyze(){
  if(!user?.access_token||!fileId||busy)return;
  const start=scope;setBusy(true);setError("");setReport(null);
  try{
   const res=await fetch(getApiBaseUrl().replace(/\/$/,"")+"/api/v1/reviews/files/"+encodeURIComponent(fileId)+"/findings",{headers:{Authorization:"Bearer "+user.access_token,apikey:process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY||""}});
   const data=await res.json();
   if(!res.ok||data.file_id!==fileId||!Array.isArray(data.findings)||!data.source_sha256)throw Error(typeof data.detail==="string"?data.detail:"Drawing findings unavailable");
   if(current.current===start){setReport(data);setReportScope(start);}
  }catch(e){if(current.current===start)setError(e instanceof Error?e.message:"Review failed");}
  finally{if(current.current===start)setBusy(false);}
 }
 async function save(f:Finding){
  if(!user||!report||reportScope!==scope||busy)return;
  if(!window.confirm("Save this observed geometry finding as a human-reviewed redline?"))return;
  const start=scope;setBusy(true);setError("");
  try{
   const comment=(f.message+" "+f.recommendation+" Layer: "+f.layer+"; source handles: "+f.handles.join(", ")+"; SHA-256: "+report.source_sha256).slice(0,2000);
   const result=await createDrawingRedline(user,fileId,{kind:"comment",x:f.x,y:f.y,comment,severity:f.severity});
   if(!result.ok)throw Error(result.error?.message||"Could not save review finding");
   if(current.current===start)onSaved();
  }catch(e){if(current.current===start)setError(e instanceof Error?e.message:"Save failed");}
  finally{if(current.current===start)setBusy(false);}
 }
 return <section className="rounded-xl border border-white/10 p-4 space-y-3 text-sm">
  <h2 className="font-semibold">Source geometry review</h2>
  <button type="button" disabled={!fileId||busy} onClick={()=>void analyze()} className="rounded border border-white/20 p-2 disabled:opacity-40">{busy?"Processing…":"Inspect drawing geometry"}</button>
  {error&&<p role="alert" className="text-amber-300">{error}</p>}
  {report&&reportScope===scope&&<><p>{report.checked_line_count} lines checked · {report.unchecked_entity_count} other entities not checked · {report.finding_count} observations</p>
  <p>{report.dimension_entity_count} DIMENSION entities · {report.text_entity_count} text entities</p>
  <p className="text-xs text-slate-400">{report.limitations}</p>
  {report.discipline_inventory&&<details className="rounded border border-white/10 p-3 space-y-2">
   <summary className="cursor-pointer font-semibold">Architectural, structural and MEP source inventory</summary>
   <p>DXF units: {report.discipline_inventory.insunits} · {report.discipline_inventory.dimension_count} dimension definitions · {report.discipline_inventory.dimension_measurement_unavailable_count} unavailable</p>
   {Object.entries(report.discipline_inventory.discipline_entity_counts).map(([discipline,count])=><p key={discipline}>{discipline}: {count} entities (layer naming hint)</p>)}
   <h3 className="font-semibold">Native dimension evidence</h3>
   {report.discipline_inventory.dimensions.map(d=><p key={d.handle} className="break-all">#{d.handle} · {d.layer} · {d.measurement===null?"Unavailable":d.measurement+" "+d.measurement_unit}{typeof d.measurement_m==="number"?" ("+d.measurement_m+" m)":""}{d.text_override_present?" · displayed text override: "+d.dimension_text:""}</p>)}
   <h3 className="font-semibold">Source annotations</h3>
   {report.discipline_inventory.notes.map(d=><p key={d.handle} className="break-all">#{d.handle} · {d.layer} · {d.text}</p>)}
   <h3 className="font-semibold">Declared block references</h3>
   {report.discipline_inventory.symbols.map(d=><p key={d.handle} className="break-all">#{d.handle} · {d.layer} · {d.block_name}</p>)}
   {report.discipline_inventory.truncated&&<p className="text-amber-200">Bounded inventory excerpt.</p>}
   <p className="text-xs text-slate-400">{report.discipline_inventory.limitations}</p>
   <button type="button" className="underline" onClick={()=>{const blob=new Blob([JSON.stringify(report,null,2)],{type:"application/json"});const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download="drawing-evidence-"+report.file_id+".json";link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}}>Download source evidence JSON</button>
  </details>}
  {report.truncated&&<p>First 100 findings shown.</p>}
  {report.findings.map((f,i)=><article key={i} className="rounded border border-white/10 p-3"><p>{f.message}</p><p className="text-xs text-slate-400">Layer: {f.layer} · Handles: {f.handles.join(", ")}</p><p>{f.recommendation}</p><button type="button" className="underline" disabled={busy} onClick={()=>void save(f)}>Accept as redline</button></article>)}
  </>}
 </section>
}
