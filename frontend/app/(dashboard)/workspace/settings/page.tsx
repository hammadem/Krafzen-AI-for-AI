"use client";

import { useState, useEffect } from "react";
import {toast} from "react-toastify";
import Link from "next/link";
import { useAuth } from "@/context/AuthContext";
import { createClient } from "@/lib/supabase/supabaseClient";
import { changePassword, forgotPassword } from "@/lib/validation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";

export default function WorkspaceSettingsPage() {
    const { user } = useAuth();
    const [first,setFirst]=useState("");
    const [last,setLast]=useState("");
    const [email,setEmail]=useState("");
    const [password,setPassword]=useState("");
    const [confirm,setConfirm]=useState("");
    const [saving,setSaving]=useState(false);
    const [notice,setNotice]=useState("");
    const [error,setError]=useState("");
    useEffect(()=>{
        setFirst(user?.firstname||"");setLast(user?.lastname||"");setEmail(user?.email||"");
    },[user?.userId,user?.firstname,user?.lastname,user?.email]);
    useEffect(()=>{setPassword("");setConfirm("");setNotice("");setError("");},[user?.userId]);
    async function save(e:React.FormEvent){
        e.preventDefault();
        if(!user?.access_token||saving)return;
        setError("");setNotice("");
        const parsed=forgotPassword.safeParse({email});
        if(!parsed.success){setError("Enter a valid email address.");return;}
        if(first.trim().length<1||last.trim().length<1||first.trim().length>100||last.trim().length>100){
            setError("First and last names must each be 1–100 characters.");return;
        }
        if(password||confirm){
            const valid=changePassword.safeParse({password,confirmPassword:confirm});
            if(!valid.success){setError(valid.error.issues[0]?.message||"Invalid new password");return;}
        }
        setSaving(true);
        try{
            const updates:{email?:string;password?:string;data:{firstname:string;lastname:string}}={
                data:{firstname:first.trim(),lastname:last.trim()}
            };
            const changedEmail=parsed.data.email!==user.email;
            if(changedEmail)updates.email=parsed.data.email;
            if(password)updates.password=password;
            const {data,error:authError}=await createClient().auth.updateUser(updates,{emailRedirectTo:window.location.origin+"/auth/callback"});
            if(authError||!data.user)throw Error(authError?.message||"Account update not confirmed");
            setPassword("");setConfirm("");
            const message=changedEmail?"Profile updated. Follow the confirmation instructions sent by your authentication provider to finish changing your email.":"Profile changes saved.";
            setNotice(message);toast.success(message);
        }catch(reason){const message=reason instanceof Error?reason.message:"Account update failed.";setError(message);toast.error(message);}
        finally{setSaving(false);}
    }
    if(!user)return <p role="status" className="p-6">Loading account…</p>;
    const linkStyle="underline text-emerald-300";
    return <div className="mx-auto max-w-4xl p-4 sm:p-8 space-y-6 text-white">
        <Card className="bg-zinc-900/50 border-zinc-800 text-white">
            <CardHeader><CardTitle>Account Profile</CardTitle><CardDescription>Manage your personal information and sign-in credentials.</CardDescription></CardHeader>
            <CardContent>
                <div className="flex items-center gap-4 mb-6">
                    <Avatar className="w-16 h-16"><AvatarImage src={user.avatar_url||undefined}/><AvatarFallback>{first[0]||user.email?.[0]?.toUpperCase()||"?"}</AvatarFallback></Avatar>
                    <p className="text-sm text-zinc-400">Custom avatar uploads are unavailable until private, authorized profile-image storage is configured.</p>
                </div>
                <form onSubmit={save} className="space-y-4">
                    <div className="grid gap-4 md:grid-cols-2">
                        <div><Label htmlFor="firstname">First Name</Label><Input id="firstname" value={first} maxLength={100} required onChange={e=>setFirst(e.target.value)}/></div>
                        <div><Label htmlFor="lastname">Last Name</Label><Input id="lastname" value={last} maxLength={100} required onChange={e=>setLast(e.target.value)}/></div>
                        <div className="md:col-span-2"><Label htmlFor="email">Email Address</Label><Input id="email" type="email" value={email} required maxLength={254} onChange={e=>setEmail(e.target.value)}/></div>
                        <div><Label htmlFor="password">New Password</Label><Input id="password" type="password" autoComplete="new-password" value={password} onChange={e=>setPassword(e.target.value)} placeholder="Leave blank to keep current"/></div>
                        <div><Label htmlFor="confirm-password">Confirm New Password</Label><Input id="confirm-password" type="password" autoComplete="new-password" value={confirm} onChange={e=>setConfirm(e.target.value)}/></div>
                    </div>
                    {error&&<p role="alert" className="text-red-300">{error}</p>}
                    {notice&&<p role="status" className="text-emerald-300">{notice}</p>}
                    <Button type="submit" disabled={saving}>{saving?"Saving…":"Save Profile Changes"}</Button>
                </form>
            </CardContent>
        </Card>
        <Card className="bg-zinc-900/50 border-zinc-800 text-white">
            <CardHeader><CardTitle>Plan &amp; Usage</CardTitle><CardDescription>Verified account entitlement and remaining requests.</CardDescription></CardHeader>
            <CardContent className="space-y-2">
                <p>Current plan: <strong>{user.subscription_plan||"Unverified"}</strong></p>
                <p>Package requests remaining: {(user.plan_requests_remaining??0).toLocaleString()} / {(user.plan_requests_total??0).toLocaleString()}</p>
                <p className="text-sm text-zinc-400">Free signup credits are not available.</p>
                <Link className={linkStyle} href="/workspace/billings">Manage subscription and billing</Link>
            </CardContent>
        </Card>
        <Card className="bg-zinc-900/50 border-zinc-800 text-white">
            <CardHeader><CardTitle>Notifications</CardTitle></CardHeader>
            <CardContent className="space-y-2"><p>Manage saved in-app notification preferences. Email and low-usage alerts are not configured here.</p><Link className={linkStyle} href="/workspace/notifications">Open notification preferences</Link></CardContent>
        </Card>
        <Card className="bg-zinc-900/50 border-zinc-800 text-white">
            <CardHeader><CardTitle>CAD / BIM interoperability</CardTitle></CardHeader>
            <CardContent className="space-y-3">
                <p>Use supported DXF/DWG and IFC import and export workflows. Native AutoCAD and Revit account connectors are not available.</p>
                <div className="flex flex-wrap gap-4"><Link className={linkStyle} href="/workspace/imports">Import CAD / Revit IFC</Link><Link className={linkStyle} href="/workspace/exports">Export project drawings</Link><Link className={linkStyle} href="/workspace/cad">Open CAD Room</Link></div>
                <p className="text-sm text-zinc-400">Bulk account export, custom API keys and account deletion are not implemented in this interface.</p>
            </CardContent>
        </Card>
    </div>;
}
