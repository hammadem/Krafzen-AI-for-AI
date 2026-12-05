"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { createClient } from "@/lib/supabase/supabaseClient";
import { getPostLoginDestination } from "@/lib/auth/postLogin";
import { authLinkError } from "@/lib/auth/emailLinks";

export default function AuthCallbackPage() {
    const router = useRouter();
    const [error, setError] = useState("");
    const [attempt, setAttempt] = useState(0);
    const [signingOut, setSigningOut] = useState(false);
    useEffect(() => {
        let active = true;
        async function complete() {
            try {
                const callback = new URL(window.location.href);
                const code = authLinkError(callback);
                if (code) {
                    throw new Error(code === "otp_expired" ? "This email verification link is invalid or has expired. Request a fresh link." : "Sign-in or verification could not be completed. Please try again.");
                }
                // createBrowserClient uses PKCE and processes the callback URL
                // during initialization. getSession waits for that initialization.
                // Do not exchange the one-time code twice.
                const supabase = createClient();
                const { data, error: authError } = await supabase.auth.getSession();
                if (authError || !data.session?.access_token) {
                    throw new Error("No authenticated session. Please restart sign-in.");
                }
                const destination = await getPostLoginDestination(data.session.access_token);
                if (active) router.replace(destination);
            } catch (cause) {
                if (active) setError(cause instanceof Error ? cause.message : "Sign-in could not be completed.");
            }
        }
        void complete();
        return () => { active = false; };
    }, [router, attempt]);
    return (
        <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-black px-6 text-center text-white">
            {error ? <>
                <p role="alert">{error}</p>
                <button type="button" onClick={() => { setError(""); setAttempt(n => n + 1); }} className="rounded bg-emerald-400 px-4 py-2 font-semibold text-black">Retry account verification</button>
                <button type="button" disabled={signingOut} onClick={async () => {
                    setSigningOut(true);
                    try {
                        const {error: logoutError} = await createClient().auth.signOut({scope:"local"});
                        if (logoutError) throw logoutError;
                        window.location.replace("/logincred");
                    } catch {
                        setError("Could not clear the current session. Retry sign out.");
                        setSigningOut(false);
                    }
                }} className="underline">{signingOut ? "Signing out…" : "Sign out and sign in again"}</button>
                <Link href="/resend-verification" className="underline">Request a new verification email</Link>
                <Link href="/forgot" className="underline">Request a password reset</Link>
            </> : <p role="status">Verifying account access… The staging server may be starting.</p>}
        </div>
    );
}
