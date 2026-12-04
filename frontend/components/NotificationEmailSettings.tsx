"use client";
import {useEffect,useState} from "react";
import {getApiBaseUrl} from "@/lib/api/utils";
type State={enabled:boolean;provider_configured:boolean;history:{notification_id:string;status:string;attempts:number;updated_at:string}[]};
export default function NotificationEmailSettings({user}:{user:User|null}){
 const [state,setState]=useState<State|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 async function request(method="GET",enabled?:boolean){
  if(!user?.access_token)throw Error("Sign in required");
  const response=await fetch(getApiBaseUrl().replace(/\/$/,"")+"/api/v1/notifications/email-preference",{method,headers:{Authorization:"Bearer "+user.access_token,apikey:process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY||"","Content-Type":"application/json"},...(method==="PUT"?{body:JSON.stringify({enabled})}:{})});
  if(!response.ok)throw Error("Email preferences unavailable");return response.json();
 }
 useEffect(()=>{if(!user?.access_token)return;let live=true;request().then(r=>live&&setState(r)).catch(()=>live&&setError("Email preferences unavailable"));return()=>{live=false;};},[user?.access_token]);
 async function change(enabled:boolean){setBusy(true);setError("");try{await request("PUT",enabled);setState(await request());}catch(e){setError(e instanceof Error?e.message:"Email preference not saved");}finally{setBusy(false);}}
 return <section className="border border-white/10 rounded p-3 text-sm space-y-2"><h2 className="font-semibold">Email alerts</h2>
 <p className="text-slate-400">Optional alerts to your verified account email. No drawing, project name or engineering content is sent. Regional organization alerts are excluded.</p>
 {error&&<p role="alert">{error}</p>}
 {state&&<><label className="flex gap-2"><input type="checkbox" disabled={busy} checked={state.enabled} onChange={e=>void change(e.target.checked)}/>Receive notification emails</label>
 <p>{state.provider_configured?"Mail provider configured; worker availability and inbox delivery are not established.":"Mail provider not configured. In-app notifications remain available."}</p>
 <button type="button" disabled={busy} className="underline" onClick={()=>void request().then(setState).catch(()=>setError("Unable to refresh email history"))}>Refresh email history</button>
 {!!state.history.length&&<details><summary>Recent delivery attempts</summary>{state.history.map(h=><p key={h.notification_id}>{h.status.replaceAll("_"," ")} · {h.attempts} attempts · {new Date(h.updated_at).toLocaleString()}</p>)}</details>}</>}
 </section>;
}
