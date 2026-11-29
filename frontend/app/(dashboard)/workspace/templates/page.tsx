import Link from "next/link";

export default function Templates(){
    return <div className="max-w-4xl mx-auto p-4 sm:p-8 text-white space-y-4">
        <h1 className="text-2xl font-semibold">Templates</h1>
        <section className="rounded-xl border border-white/10 p-6 space-y-3">
            <h2 className="font-semibold">Template catalog unavailable</h2>
            <p className="text-slate-400">The reusable project-template catalog is not configured. No sample projects or template downloads are presented as functional.</p>
            <p>Start a new project, generate measured parametric CAD geometry, or import an existing drawing instead.</p>
            <div className="flex flex-wrap gap-4 text-emerald-300 underline">
                <Link href="/workspace">New project</Link>
                <Link href="/workspace/cad">Open CAD Room</Link>
                <Link href="/workspace/imports">Import drawings</Link>
            </div>
        </section>
    </div>;
}
