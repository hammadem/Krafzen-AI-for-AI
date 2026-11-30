import Link from "next/link";
import { X } from "lucide-react";
interface CommentSidebarProps {
  isOpen:boolean;
  onClose:()=>void;
  currentUser:string;
}
export function CommentSidebar({isOpen,onClose}:CommentSidebarProps){
 if(!isOpen)return null;
 return <aside aria-label="Project review workflows" className="fixed inset-y-0 right-0 w-80 max-w-full bg-zinc-900 border-l border-white/10 shadow-2xl flex flex-col z-50 text-white">
  <div className="flex justify-between items-center p-4 border-b border-white/10">
   <h2 className="font-semibold">Project review workflows</h2>
   <button type="button" aria-label="Close review workflows" onClick={onClose}><X className="w-5 h-5"/></button>
  </div>
  <div className="p-4 space-y-4 text-sm">
   <p>Use the saved, source-linked review and field workflows. Unlinked design-session comments are not persisted or shared.</p>
   <Link href="/workspace/reviews" onClick={onClose} className="block underline text-emerald-300">Open drawing reviews and redlines</Link>
   <Link href="/workspace/field" onClick={onClose} className="block underline text-emerald-300">Open field observations and notes</Link>
  </div>
 </aside>;
}
