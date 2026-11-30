"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertCircle, FileUp, Loader2, RefreshCw } from "lucide-react";
import FilesPanel from "@/components/FilesPanel";
import ImportRuntimeEvidence from "@/components/ImportRuntimeEvidence";
import { useAuth } from "@/context/AuthContext";
import { getAllProjects } from "@/lib/api/api";

type ImportProject = { id: string; title?: string | null; input_text?: string | null };

function rows<T>(input: unknown, keys: string[]): T[] {
    if (Array.isArray(input)) return input as T[];
    if (input && typeof input === "object") {
        const source = input as Record<string, unknown>;
        for (const key of keys) {
            if (Array.isArray(source[key])) return source[key] as T[];
        }
    }
    return [];
}

export default function ImportsPage() {
    const { user } = useAuth();
    const [projects, setProjects] = useState<ImportProject[]>([]);
    const [projectId, setProjectId] = useState("");
    const [loadingProjects, setLoadingProjects] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [reloadProjects, setReloadProjects] = useState(0);

    useEffect(() => {
        if (!user?.access_token || !user.userId) {
            setProjects([]);
            setProjectId("");
            return;
        }
        let active = true;
        setLoadingProjects(true);
        setError(null);
        const load = async () => {
            const found: ImportProject[] = [];
            for (let page = 1; page <= 100; page++) {
                const result = await getAllProjects(user, user.userId || "", page, 100);
                if (!active) return;
                if (!result.ok) throw new Error(result.error?.message || "Cannot load projects.");
                const batch = rows<ImportProject>(result.data, ["projects", "data", "items"]);
                found.push(...batch);
                if (batch.length < 100) {
                    setProjects(found);
                    const requested=new URLSearchParams(window.location.search).get("project");
                    setProjectId(prior=>found.some(p=>p.id===requested)?requested!:found.some(p=>p.id===prior)?prior:found.length===1?found[0].id:"");
                    return;
                }
            }
            throw new Error("Project list exceeds the supported page range.");
        };
        void load().catch((cause: unknown) => {
            if (active) setError(cause instanceof Error ? cause.message : "Cannot load projects.");
        }).finally(() => {
            if (active) setLoadingProjects(false);
        });
        return () => { active = false; };
        // Auth token scopes this data. Do not refetch on unrelated user object updates.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [user?.access_token, user?.userId, reloadProjects]);

    return (
        <div className="flex-1 overflow-y-auto p-6 sm:p-8 text-white">
            <div className="max-w-4xl space-y-6">
                <div className="flex items-center justify-between gap-3 flex-wrap">
                    <div>
                        <h1 className="text-2xl font-semibold">CAD / BIM Imports</h1>
                        <p className="mt-1 text-sm text-[#94a3b8]">
                            Upload drawings, models and documents directly into a project.
                        </p>
                    </div>
                    <button
                        type="button"
                        onClick={() => setReloadProjects(x=>x+1)}
                        disabled={loadingProjects}
                        className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-3 py-2 text-sm disabled:opacity-40"
                    >
                        <RefreshCw className="h-4 w-4" /> Refresh
                    </button>
                </div>

                <div className="rounded-xl border border-[#54e3b5]/20 bg-[#54e3b5]/5 p-4 text-sm text-[#c9d8d2]">
                    Supported: ASCII DXF and DWG (25 MB), IFC (40 MB), PDF, DOCX, XLSX, CSV,
                    PNG/JPEG/WebP images and ZIP packages (25 MB each). The backend
                    scans, validates, extracts source metadata and stores every file
                    in the selected project. Document text/metadata extraction and optional local image OCR do not constitute verified engineering measurements.
                    DWG imports require a native converter and malware scanner; output is a genuine DXF with source provenance. Revit models can be imported through the local RVT-to-IFC bridge below. Native server RVT conversion and sovereign-tenant imports remain unavailable.
                </div>

                {error && <div role="alert" className="flex gap-2 rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-200">
                    <AlertCircle className="h-5 w-5 shrink-0" /> {error}
                </div>}

                {!user?.access_token ? (
                    <div className="rounded-xl border border-white/10 p-5">
                        Sign in to access projects and file imports.
                        <Link href="/login" className="ml-2 text-[#54e3b5] underline">Sign in</Link>
                    </div>
                ) : (
                    <>
                        <ImportRuntimeEvidence/>
                        <section className="space-y-4 rounded-xl border border-white/10 bg-white/5 p-5">
                            <div className="flex items-center gap-2">
                                <FileUp className="h-5 w-5 text-[#54e3b5]" />
                                <h2 className="font-semibold">Choose a project</h2>
                            </div>

                            {loadingProjects ? (
                                <p role="status" className="flex items-center gap-2 text-sm text-[#94a3b8]">
                                    <Loader2 className="h-4 w-4 animate-spin" /> Loading projects…
                                </p>
                            ) : projects.length === 0 ? (
                                <p className="text-sm text-[#94a3b8]">
                                    No available projects. <Link href="/workspace/projects" className="underline text-[#54e3b5]">Create a project</Link> first.
                                </p>
                            ) : (
                                <div className="grid gap-4 sm:grid-cols-2">
                                    <label className="text-sm">
                                        <span className="block mb-2">Project</span>
                                        <select aria-label="Project for import" value={projectId}
                                            onChange={(e) => setProjectId(e.target.value)}
                                            className="w-full rounded-lg border border-white/20 bg-[#0f172a] p-2"
                                        >
                                            <option value="">Choose a project</option>
                                            {projects.map((project) => (
                                                <option key={project.id} value={project.id}>
                                                    {project.title || project.input_text?.trim() || "Untitled project"}
                                                </option>
                                            ))}
                                        </select>
                                    </label>
                                </div>
                            )}
                        </section>

                        {projectId && !loadingProjects && (
                            <section className="rounded-xl border border-white/10 bg-white/5 p-5">
                                <h2 className="font-semibold mb-3">Project files</h2>
                                <FilesPanel key={(user?.userId||"")+":"+projectId} projectId={projectId} />
                            </section>
                        )}
                    </>
                )}
            </div>
        </div>
    );
}
