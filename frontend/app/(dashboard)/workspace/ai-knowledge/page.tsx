"use client";
import Link from "next/link";
import {useApiResource} from "@/hooks/useApiResource";
import {getAecModelRegistry} from "@/lib/api/api";
type Independent={correct:number;total:number;baseline_correct?:number|null;macro_f1?:number;scope:string;source_url:string;license:string;limitation:string;class_results?:{label:string;correct:number;total:number}[]};
type Model={name:string;mode:string;runtime_available:boolean;training_count?:number;evaluation_count?:number;correct?:number;baseline_correct?:number;accepted_count?:number;accepted_correct?:number;class_results?:{label:string;correct:number;total:number}[];scope:string;workspace_path?:string;workflow_run?:string;artifact?:string;artifact_retention_days?:number;source_sha256?:string;optimizer_steps?:number;previous_adapter_correct?:number;development_count?:number;selected_candidate?:string;development_macro_f1?:Record<string,number>;independent_evaluation?:Independent};
type Source={name:string;url:string;license:string;commercial_use:string;format:string;category:string;processing:string;training_use:string;version:string};
type Reference={dataset_id:string;title:string;schema:string;source_url:string;sha256:string;license:string};
type Score={correct:number;total:number};
type Round={model:string;workflow_run:string;artifact:string;artifact_retention_days:number;training_rows:number;production_approved:boolean;scope:string;optimizer_steps?:number;selected_step?:number;heldout?:Score;external?:Score;abstention?:Score;synthetic?:Score;synthetic_known?:Score;synthetic_missing?:Score;legacy_abstention?:Score;holdout?:Score;accepted_holdout?:Score;accepted_external?:Score;dxf_transfer?:Score;gate_met?:boolean};
type Readiness={status:string;professional_verification:string;comprehensive_accuracy_established:boolean;release_scope:string;disciplines:{name:string;state:string;reason:string}[];review_requirements:string[]};
type Registry={release_readiness?:Readiness;reference_count:number;references:Reference[];datasets:Source[];models:Model[];training_rounds?:Round[];scope:string};
function select(raw:unknown):Registry{
 const data=raw as Registry;
 if(!data||!Array.isArray(data.models)||!Array.isArray(data.datasets)||!Array.isArray(data.references)||typeof data.reference_count!=="number")throw Error("Invalid model registry");
 return data;
}
export default function AiKnowledge(){
 const {data,isLoading,isError,error,refetch}=useApiResource<Registry|null>({fetcher:getAecModelRegistry,select,fallback:null});
 return <main className="flex-1 overflow-y-auto p-6 sm:p-8 text-white space-y-5">
 <h1 className="text-2xl font-semibold">AI &amp; Knowledge Evidence</h1>
 <p className="text-slate-400">Actual model evaluation records, approved source references and dataset rights. Experimental results are not engineering approval.</p>
 <button type="button" className="rounded border border-white/20 px-3 py-2" disabled={isLoading} onClick={refetch}>Refresh model evidence</button>
 {isLoading&&<p role="status">Loading model evidence…</p>}
 {isError&&<p role="alert">{error?.message||"Model evidence unavailable"}</p>}
 {data&&!isLoading&&!isError&&<>
 {data.release_readiness&&<section className="rounded-xl border border-amber-400/30 p-4 space-y-2 text-sm"><h2 className="font-semibold text-amber-200">Comprehensive release verification: {data.release_readiness.status}</h2><p>Professional verification: {data.release_readiness.professional_verification.replaceAll("_"," ")}.</p><p>{data.release_readiness.release_scope}</p>{data.release_readiness.disciplines.map(d=><p key={d.name}>{d.name}: {d.state} — {d.reason}</p>)}<details><summary>Independent professional review requirements</summary>{data.release_readiness.review_requirements.map(q=><p key={q}>{q}</p>)}</details></section>}
 <section className="grid gap-3 md:grid-cols-2">{data.models.map(m=><article key={m.name} className="rounded-xl border border-white/10 p-4 space-y-2">
 <h2 className="font-semibold">{m.name}</h2>
 <p className={m.runtime_available?"text-emerald-300":"text-amber-200"}>{m.runtime_available?"Runtime path available (scope limited)":"Runtime not enabled"}</p>
 <p className="text-xs text-slate-400">{m.mode.replaceAll("_"," ")}</p>
 {m.training_count!==undefined&&<p>Training: {m.training_count} · Evaluation: {m.evaluation_count} · Correct: {m.correct}/{m.evaluation_count}</p>}
 {m.baseline_correct!==undefined&&<p>Baseline: {m.baseline_correct}/{m.evaluation_count}</p>}
 {m.accepted_count!==undefined&&<div className="text-sm space-y-1"><p>Raw top-choice accuracy: {m.correct}/{m.evaluation_count}</p><p>Confidence threshold accepted: {m.accepted_count}/{m.evaluation_count}; correct among accepted: {m.accepted_correct}/{m.accepted_count}. Remaining crops were abstentions on this synthetic holdout.</p><p className="text-amber-200">Not validated on independent real-world drawings.</p></div>}
 {m.class_results&&<details className="text-sm"><summary>Per-class raw evaluation results</summary>{m.class_results.map(c=><p key={c.label}>{c.label.replaceAll("_"," ")}: {c.correct}/{c.total}</p>)}</details>}
 {m.optimizer_steps!==undefined&&<p>Optimizer steps: {m.optimizer_steps}; previous adapter: {m.previous_adapter_correct}/{m.evaluation_count}.</p>}
 {m.selected_candidate&&<p>Selected on {m.development_count} development rows: {m.selected_candidate.replaceAll("_"," ")}.</p>}
 {m.development_macro_f1&&<details className="text-sm"><summary>Building-disjoint development macro F1</summary>{Object.entries(m.development_macro_f1).map(([k,v])=><p key={k}>{k.replaceAll("_"," ")}: {(v*100).toFixed(2)}%</p>)}</details>}
 {m.independent_evaluation&&<section className="rounded border border-amber-400/30 p-3 space-y-2 text-sm">
 <h3 className="font-semibold">Independent-source evaluation</h3>
 <p>{m.independent_evaluation.correct}/{m.independent_evaluation.total} correct ({(100*m.independent_evaluation.correct/m.independent_evaluation.total).toFixed(1)}%){m.independent_evaluation.baseline_correct!=null&&<>; baseline {m.independent_evaluation.baseline_correct}/{m.independent_evaluation.total}</>}.</p>
 {m.independent_evaluation.macro_f1!==undefined&&<p>Macro F1: {(m.independent_evaluation.macro_f1*100).toFixed(1)}%</p>}
 {m.independent_evaluation.class_results?.map(c=><p key={c.label}>{c.label}: {c.correct}/{c.total}</p>)}
 <p>{m.independent_evaluation.scope}</p><p className="text-amber-200">{m.independent_evaluation.limitation}</p>
 <a className="underline" href={m.independent_evaluation.source_url} target="_blank" rel="noreferrer">Independent reference source</a><p>{m.independent_evaluation.license}</p>
 </section>}
 <p className="text-sm">{m.scope}</p>
 {m.workspace_path&&<Link className="underline" href={m.workspace_path}>Open workflow</Link>}
 {m.workflow_run&&<a className="block underline" href={m.workflow_run} target="_blank" rel="noreferrer">Training run evidence</a>}
 {m.artifact&&<a className="block underline" href={m.artifact} target="_blank" rel="noreferrer">Experimental model and metrics ({m.artifact_retention_days}-day CI retention)</a>}
 </article>)}</section>
 {data.training_rounds&&<section className="rounded-xl border border-white/10 p-4 space-y-3"><h2 className="font-semibold">Verified training rounds (experimental)</h2>
 {data.training_rounds.map(r=><details key={r.model} className="border-b border-white/10 pb-2 text-sm"><summary>{r.model.replaceAll("_"," ")} · {r.training_rows} training rows</summary>
 {([["Held-out references",r.heldout],["External source regression",r.external],["Missing evidence",r.abstention],["Synthetic test",r.synthetic],["Synthetic known",r.synthetic_known],["Synthetic missing",r.synthetic_missing],["Legacy missing evidence",r.legacy_abstention],["Held-out classification",r.holdout],["Accepted held-out",r.accepted_holdout],["Accepted external",r.accepted_external],["Original DXF transfer",r.dxf_transfer]] as [string,Score|undefined][]).map(([label,s])=>s&&<p key={label}>{label}: {s.correct}/{s.total} ({(100*s.correct/s.total).toFixed(1)}%)</p>)}
 {r.optimizer_steps!==undefined&&<p>Training steps: {r.optimizer_steps}{r.selected_step!==undefined&&<>; development-selected checkpoint: {r.selected_step}</>}</p>}
 <p className="text-amber-200">Experimental only. {r.scope}</p>
 <a className="block underline" href={r.workflow_run} target="_blank" rel="noreferrer">Training run</a>
 <a className="block underline" href={r.artifact} target="_blank" rel="noreferrer">Experimental artifact ({r.artifact_retention_days}-day CI retention)</a>
 </details>)}</section>}
 <section className="rounded-xl border border-white/10 p-4 space-y-3"><h2 className="font-semibold">Approved IFC references ({data.reference_count})</h2>
 {data.references.map(row=><details key={row.dataset_id} className="border-b border-white/10 pb-2 text-sm"><summary>{row.title} · {row.schema}</summary><p>{row.license}</p><p className="break-all text-xs">SHA-256: {row.sha256}</p><a className="underline" href={row.source_url} target="_blank" rel="noreferrer">Original source</a></details>)}
 </section>
 <section className="rounded-xl border border-white/10 p-4 space-y-3"><h2 className="font-semibold">Dataset license register</h2>
 {data.datasets.map(source=><details key={source.name} className="border-b border-white/10 pb-2 text-sm"><summary>{source.name} · {source.license}</summary><p>Rights: {source.commercial_use}</p><p>Processing: {source.processing}</p><p>Training: {source.training_use}</p><p>Version: {source.version}</p>{source.url.startsWith("https://")&&<a className="underline" href={source.url} target="_blank" rel="noreferrer">Publisher source</a>}</details>)}
 </section><p className="text-xs text-slate-400">{data.scope}</p>
 </>}
 </main>;
}
