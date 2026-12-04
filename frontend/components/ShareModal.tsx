import Link from "next/link";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";

interface ShareModalProps {
  isOpen:boolean;
  onClose:()=>void;
  sessionTitle:string;
  previewImage?:string;
}
export function ShareModal({isOpen,onClose,sessionTitle}:ShareModalProps){
 return <Dialog open={isOpen} onOpenChange={open=>{if(!open)onClose();}}>
  <DialogContent className="bg-zinc-900 text-white border-white/10">
   <DialogHeader><DialogTitle>Share a project</DialogTitle><DialogDescription>{sessionTitle} is a private design session. A copied browser URL does not grant another account access.</DialogDescription></DialogHeader>
   <p className="text-sm">Manage workspace membership and project assignments through the authorized collaboration workflow. Download an approved artifact to distribute it separately.</p>
   <Link className="underline text-emerald-300" href="/workspace/members" onClick={onClose}>Manage members</Link>
   <Link className="underline text-emerald-300" href="/workspace/projects" onClick={onClose}>Manage project assignments</Link>
   <Link className="underline text-emerald-300" href="/workspace/exports" onClick={onClose}>Open export history</Link>
  </DialogContent>
 </Dialog>;
}
