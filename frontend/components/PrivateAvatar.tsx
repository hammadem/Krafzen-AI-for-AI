"use client";
import {useState,useRef,useEffect} from "react";
import {useAuth} from "@/context/AuthContext";
import {assetRequest,readAvatar} from "@/lib/api/personalAssets";
import {Avatar,AvatarImage,AvatarFallback} from "@/components/ui/avatar";

export default function PrivateAvatar(){
 const {user,setPrivateAvatar}=useAuth();
 const [initials,setInitials]=useState(""),[color,setColor]=useState("teal"),[busy,setBusy]=useState(false),[status,setStatus]=useState(""),[error,setError]=useState("");
 const current=useRef(user?.userId);current.current=user?.userId;
 useEffect(()=>{setInitials((user?.firstname?.[0]||"")+(user?.lastname?.[0]||""));setStatus("");setError("");},[user?.userId]);
 async function save(path:string,method:string,body?:unknown){
  if(!user?.access_token||busy)return;
  const id=user.userId;if(!id)return;setBusy(true);setStatus("");setError("");
  try{
   await assetRequest(user.access_token,path,method,body);
   const avatar=await readAvatar(user.access_token);
   if(current.current===id){setPrivateAvatar(id,avatar);setStatus(avatar?"Avatar saved.":"Avatar removed.");}
  }catch(e){if(current.current===id)setError(e instanceof Error?e.message:"Avatar update failed.");}
  finally{if(current.current===id)setBusy(false);}
 }
 return <section className="mb-6 space-y-3 border border-white/10 rounded-lg p-4">
  <div className="flex items-center gap-4"><Avatar className="w-16 h-16"><AvatarImage src={user?.avatar_url||undefined}/><AvatarFallback>{user?.firstname?.[0]||"?"}</AvatarFallback></Avatar><p className="text-sm">Private profile avatar. Generate initials or upload a scanned photo (PNG, JPEG or WebP, up to 2 MiB).</p></div>
  <div className="flex flex-wrap gap-3 items-end">
   <label>Initials<input aria-label="Avatar initials" maxLength={3} value={initials} onChange={e=>setInitials(e.target.value)} className="block w-20 p-2 rounded bg-zinc-800"/></label>
   <label>Color<select aria-label="Avatar color" value={color} onChange={e=>setColor(e.target.value)} className="block p-2 rounded bg-zinc-800">{["teal","blue","violet","slate"].map(c=><option key={c}>{c}</option>)}</select></label>
   <button type="button" disabled={busy||! /^[A-Za-z0-9]{1,3}$/.test(initials)} onClick={()=>void save("users/avatar/initials","PUT",{text:initials,color})} className="underline text-emerald-300 disabled:opacity-40">Save initials avatar</button>
  </div>
  <label className="block text-sm">Upload avatar photo<input type="file" aria-label="Upload avatar photo" accept="image/png,image/jpeg,image/webp" disabled={busy} onChange={e=>{const file=e.target.files?.[0];e.target.value="";if(file){if(file.size>2*1024*1024){setError("Maximum upload size is 2 MiB.");return;}void save("users/avatar","PUT",file);}}}/></label>
  <button type="button" disabled={busy||!user?.avatar_url} className="underline text-red-300 disabled:opacity-40" onClick={()=>void save("users/avatar","DELETE")}>Remove avatar</button>
  {busy&&<p role="status">Saving avatar…</p>}{status&&<p role="status">{status}</p>}{error&&<p role="alert" className="text-red-300">{error}</p>}
 </section>;
}
