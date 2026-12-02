"use client";
import AecIntentPreview from "@/components/AecIntentPreview";
import { downloadRasterImage } from "@/lib/downloadRasterImage";
import React, { useState, useEffect, useRef } from 'react';
import { useChat } from '@/context/ChatContext';
import { useAuth } from '@/context/AuthContext';
import { 
  Plus, 
  Trash2, 
  Search,
  Download,
  Share2,
  Mic,
  Send,
  Undo2,
  Redo2,
  MessageCircle,
  MessageSquare,
  ChevronsLeft,
  ThumbsUp,
  ThumbsDown,
  Check,
  X,
  LayoutGrid,
  Box,
  Code2,
  FileEdit,
  Settings,
  LogOut,
  Clock,
  Shield,
  FileText,
  Loader2,
  Image as ImageIcon
} from 'lucide-react';
import Link from 'next/link';
import { formatDate } from '@/lib/utils';
import { Button } from "@/components/ui/button";
import { downloadComplianceReportTxt } from "@/lib/complianceReport";
import { type CompliancePayload, type ChatDrawingEvidence, fetchChatDrawingEvidence, downloadDesignFile, downloadDxf } from "@/lib/api/chat";
import { createClient } from "@/lib/supabase/supabaseClient";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Dialog, DialogContent, DialogTrigger, DialogTitle } from "@/components/ui/dialog";
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import {
    Popover,
    PopoverContent,
    PopoverTrigger,
} from "@/components/ui/popover";
import { ShareModal } from "./ShareModal";
import { CommentSidebar } from "./CommentSidebar";


function ComplianceStrip({ data, projectName }: { data: CompliancePayload; projectName: string }) {
    const band =
        data.status_label === "good"
            ? "border-emerald-500/40 bg-emerald-950/30"
            : data.status_label === "needs_review"
                ? "border-amber-500/40 bg-amber-950/20"
                : data.status_label === "not_compliant"
                    ? "border-red-500/40 bg-red-950/25"
                    : "border-white/15 bg-black/30";

    const label =
        data.status_label === "good"
            ? "Good"
            : data.status_label === "needs_review"
                ? "Needs review"
                : data.status_label === "not_compliant"
                    ? "Not compliant"
                    : "Insufficient data";

    return (
        <div className={`mt-2 rounded-lg border p-2.5 text-[10px] space-y-2 ${band}`}>
            <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="font-semibold text-gray-200 uppercase tracking-tight">{data.jurisdiction_label}</span>
                {data.score_percent != null ? (
                    <span className="text-gray-100 tabular-nums">
                        Score: <strong>{data.score_percent}%</strong>
                        <span className="text-gray-400"> · {label}</span>
                    </span>
                ) : (
                    <span className="text-gray-400 font-medium">{label}</span>
                )}
            </div>
            {data.violations.length > 0 && (
                <ul className="list-disc pl-4 space-y-1 text-gray-400 leading-tight">
                    {data.violations.map((v, i) => (
                        <li key={`${v.rule_id}-${i}`}>{v.message}</li>
                    ))}
                </ul>
            )}
            <div className="flex flex-wrap gap-2 pt-1.5 border-t border-white/5">
                <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="text-[9px] h-6 border-white/10 text-gray-300 hover:bg-white/10 px-2 rounded-md"
                    onClick={() => downloadComplianceReportTxt(projectName, data)}
                >
                    <FileText className="w-2.5 h-2.5 mr-1 shrink-0" />
                    Download report
                </Button>
            </div>
            <p className="text-[9px] leading-snug text-gray-500">{data.disclaimer}</p>
        </div>
    );
}

export default function WorkspaceLayout() {
  const { 
    messages, 
    sessions, 
    currentSessionId, 
    isLoading,
    isLoadingMessages,
    inputValue, 
    setInputValue, 
    setCurrentSessionId, 
    handleSendMessage, 
    createNewChat, 
    deleteSession,
    chatJurisdiction,
    setChatJurisdiction,
    onMessageFeedback,
    onSuggestionDecision,
    hasMoreMessages,
    loadMoreMessages
  } = useChat();
  const { user, logout, session } = useAuth();
  
  const [activeTab, setActiveTab] = useState('parameters');
  const [designSearch, setDesignSearch] = useState('');
  const filteredSessions = sessions.filter(s => s.title.toLowerCase().includes(designSearch.trim().toLowerCase()));
  const [isRecording, setIsRecording] = useState(false);
  const [transcribing,setTranscribing]=useState(false);
  const micStream=useRef<MediaStream|null>(null);
  const micEpoch=useRef(0);
  const micBusy=useRef(false);
  const micTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const [voiceDraft,setVoiceDraft]=useState(false);
  useEffect(()=>{return()=>{micEpoch.current++;if(micTimer.current)clearTimeout(micTimer.current);micTimer.current=null;const r=mediaRecorderRef.current;if(r&&r.state!=="inactive"){r.onstop=null;r.stop();}micStream.current?.getTracks().forEach(t=>t.stop());};},[user?.userId,currentSessionId]);
  const [showAccountMenu, setShowAccountMenu] = useState(false);
  const [isShareModalOpen, setIsShareModalOpen] = useState(false);
  const [isCommentSidebarOpen, setIsCommentSidebarOpen] = useState(false);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const promptInputRef = useRef<HTMLTextAreaElement>(null);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  
  const [outputFormat,setOutputFormat]=useState<'DXF'|'DWG'>('DXF');
  const [zoom,setZoom]=useState(100);
  const [exportBusy,setExportBusy]=useState(false);
  const [actionError,setActionError]=useState("");
  // Canvas View Mode state
  const [canvasViewMode, setCanvasViewMode] = useState<'2d' | 'code' | 'chat'>('2d');
  const [isChatOverlayCollapsed, setIsChatOverlayCollapsed] = useState(false);
  const [feedbackPopoverMessageId, setFeedbackPopoverMessageId] = useState<string | null>(null);
  const [feedbackReason, setFeedbackReason] = useState("");
  const [suggestionDecisions, setSuggestionDecisions] = useState<Record<string, 'accepted' | 'rejected'>>({});
  const [suggestionErrors, setSuggestionErrors] = useState<Record<string, string>>({});
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);
  const [designDownload, setDesignDownload] = useState<{
    kind: 'dxf' | 'dwg';
    messageId: string;
  } | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const threadMessagesRef = useRef<HTMLDivElement>(null);

  const displayMessages = (() => {
    if (!selectedMessageId) return messages;
    const idx = messages.findIndex(m => m.id === selectedMessageId);
    return idx === -1 ? messages : messages.slice(0, idx + 1);
  })();

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const handleSuggestionDecision = async (
    messageId: string,
    decision: 'accepted' | 'rejected'
  ) => {
    try {
      setSuggestionErrors((current) => {
        const next = { ...current };
        delete next[messageId];
        return next;
      });
      await onSuggestionDecision(messageId, decision);
      setSuggestionDecisions((current) => ({ ...current, [messageId]: decision }));
    } catch (error) {
      setSuggestionErrors((current) => ({
        ...current,
        [messageId]: error instanceof Error ? error.message : "Could not record the suggestion decision.",
      }));
    }
  };

  useEffect(() => {
    if (canvasViewMode === 'chat') {
      scrollToBottom();
    }
  }, [messages, displayMessages, canvasViewMode]);

  useEffect(() => {
    if (!isChatOverlayCollapsed && threadMessagesRef.current) {
      threadMessagesRef.current.scrollTop = threadMessagesRef.current.scrollHeight;
    }
  }, [messages, displayMessages, isChatOverlayCollapsed, selectedMessageId]);

  useEffect(() => {
    setSelectedMessageId(null);
    setZoom(100);setActionError("");
  }, [messages.length, currentSessionId]);
  useEffect(()=>{setIsRecording(false);setTranscribing(false);setVoiceDraft(false);},[user?.userId,currentSessionId]);

  const handleDownloadMessageImage = async (imageUrl: string) => {
      try { await downloadRasterImage(imageUrl); }
      catch (error) { alert(error instanceof Error ? error.message : "Image download failed."); }
  };

  // Close account menu on outside click
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (accountMenuRef.current && !accountMenuRef.current.contains(e.target as Node)) {
        setShowAccountMenu(false);
      }
    };
    if (showAccountMenu) document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [showAccountMenu]);

  const handleMicClick=async()=>{
    if(isRecording){if(mediaRecorderRef.current?.state==="recording")mediaRecorderRef.current.stop();setIsRecording(false);return;}
    if(transcribing||micBusy.current||!session?.access_token)return;
    if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==="undefined"){setActionError("Voice recording is unavailable in this browser.");return;}
    micBusy.current=true;setActionError("");
    const epoch=micEpoch.current;
    let stream:MediaStream|undefined;
    try{
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      if(epoch!==micEpoch.current){stream.getTracks().forEach(t=>t.stop());return;}
      micStream.current=stream;
      const recorder=new MediaRecorder(stream);
      mediaRecorderRef.current=recorder;chunksRef.current=[];
      let recordedBytes=0;
      recorder.ondataavailable=e=>{if(e.data.size>0){recordedBytes+=e.data.size;if(recordedBytes<=8*1024*1024)chunksRef.current.push(e.data);else if(recorder.state==="recording")recorder.stop();}};
      recorder.onstop=async()=>{
        if(micTimer.current)clearTimeout(micTimer.current);micTimer.current=null;
        stream?.getTracks().forEach(t=>t.stop());
        if(epoch!==micEpoch.current)return;
        setIsRecording(false);setTranscribing(true);
        try{
          if(recordedBytes>8*1024*1024)throw Error("Recording exceeded 8 MB.");
          const blob=new Blob(chunksRef.current,{type:recorder.mimeType||"audio/webm"});
          if(!blob.size)throw Error("No audio recorded.");
          const {transcribeAudio}=await import("@/lib/api/chat");
          const text=await transcribeAudio(blob,session.access_token,currentSessionId);
          if(epoch===micEpoch.current){setInputValue(text);setVoiceDraft(true);}
        }catch(e){if(epoch===micEpoch.current)setActionError(e instanceof Error?e.message:"Transcription failed.");}
        finally{if(epoch===micEpoch.current)setTranscribing(false);}
      };
      recorder.start(1000);setIsRecording(true);
      micTimer.current=setTimeout(()=>{if(recorder.state==="recording")recorder.stop();},55000);
    }catch(e){stream?.getTracks().forEach(t=>t.stop());setActionError("Could not access microphone. Check browser permissions.");}
    finally{micBusy.current=false;}
  };

  useEffect(() => {
    if (promptInputRef.current) {
      promptInputRef.current.style.height = 'auto';
      promptInputRef.current.style.height = Math.min(promptInputRef.current.scrollHeight, 140) + 'px';
    }
  }, [inputValue]);

  const currentSession = sessions.find(s => s.id === currentSessionId);
  
  // Shared Subscription Logic
  const isTrial = !user?.has_active_subscription;
  const plan = (user?.subscription_plan || 'free').toLowerCase();
  const totalRequests=user?.plan_requests_total??0;
  const currentRequests = !isTrial ? (user?.plan_requests_remaining ?? 0) : 0;
  const displayTotalRequests = totalRequests;
  const requestsPercentage = displayTotalRequests > 0
    ? Math.min(100, (currentRequests / displayTotalRequests) * 100)
    : 0;

  const assistantImageMessages = messages.filter(m => m.role === 'assistant' && m.imageUrl);
  const selectedMsg = selectedMessageId 
    ? messages.find(m => m.id === selectedMessageId) 
    : null;
  const lastImage = selectedMsg?.imageUrl || (assistantImageMessages.length > 0 ? assistantImageMessages[assistantImageMessages.length - 1].imageUrl : undefined);
  const activeMessage = selectedMsg || (assistantImageMessages.length > 0 ? assistantImageMessages[assistantImageMessages.length - 1] : null);
  const [drawingEvidence,setDrawingEvidence]=useState<ChatDrawingEvidence|null>(null);
  const [evidenceError,setEvidenceError]=useState("");
  const [evidenceLoading,setEvidenceLoading]=useState(false);
  const [hiddenCadLayers,setHiddenCadLayers]=useState<string[]>([]);
  useEffect(()=>{
    setDrawingEvidence(null);setEvidenceError("");setEvidenceLoading(false);setHiddenCadLayers([]);
    if(!activeMessage?.id||!activeMessage.imageUrl||!session?.access_token)return;
    const controller=new AbortController();
    setEvidenceLoading(true);
    void fetchChatDrawingEvidence(activeMessage.id,session.access_token,controller.signal).then(data=>{
      if(!controller.signal.aborted)setDrawingEvidence(data);
    }).catch(error=>{
      if(!controller.signal.aborted)setEvidenceError(error instanceof Error?error.message:"Drawing evidence unavailable.");
    }).finally(()=>{if(!controller.signal.aborted)setEvidenceLoading(false);});
    return()=>controller.abort();
  },[activeMessage?.id,activeMessage?.imageUrl,session?.access_token,user?.userId]);
  const currentEvidence=drawingEvidence?.message_id===activeMessage?.id?drawingEvidence:null;
  const nativeEvidence=currentEvidence?.mode==="native_measured"?currentEvidence:null;
  const measured=nativeEvidence?.geometry;
  const nativeBounds=nativeEvidence?.bounds;
  const [selectedEntityHandle,setSelectedEntityHandle]=useState("");
  useEffect(()=>{setSelectedEntityHandle("");},[activeMessage?.id]);
  const isNativePreview=!!nativeBounds&&nativeBounds.length===4&&nativeBounds.every(Number.isFinite)&&nativeBounds[2]>nativeBounds[0]&&nativeBounds[3]>nativeBounds[1];



  const handleRasterExport = async (format:'DXF'|'DWG') => {
    if(!lastImage||exportBusy||!session?.access_token)return;
    setExportBusy(true);setActionError("");
    try{
      const blob=await downloadDesignFile(lastImage,format==='DXF'?'dxf':'dwg',activeMessage?.content,session.access_token,undefined,activeMessage?.id);
      const url=URL.createObjectURL(blob), link=document.createElement('a');
      link.href=url;link.download="design_"+currentSessionId+"."+format.toLowerCase();
      document.body.appendChild(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){setActionError(e instanceof Error?e.message:"Drawing conversion failed.");}
    finally{setExportBusy(false);}
  };
  const handleExport=()=>void handleRasterExport(outputFormat);
  const handleDxfExport=()=>void handleRasterExport('DXF');
  const handleDownloadImage=async()=>{
    if(!lastImage)return;
    setActionError("");
    try{await downloadRasterImage(lastImage);}
    catch(e){setActionError(e instanceof Error?e.message:"Image download failed.");}
  };
  const versionIndex=selectedMessageId?assistantImageMessages.findIndex(m=>m.id===selectedMessageId):assistantImageMessages.length-1;
  const selectVersion=(index:number)=>{
    if(index<0||index>=assistantImageMessages.length)return;
    setSelectedMessageId(assistantImageMessages[index].id);setCanvasViewMode('2d');
  };

  return (
    <div className="workspace-app">
      {/* ============ TOPBAR ============ */}
      <header className="workspace-topbar" role="banner">
        <div className="workspace-topbar-left">
          <Link href="/" className="workspace-brand" aria-label="Krafzen AI home">
            <div className="workspace-brand-mark" aria-hidden="true">
              <svg viewBox="0 0 45 42" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path d="M16.4642 1.54449C16.9906 1.03557 17.4471 0.435356 18.0551 0.0196732C20.454 -0.0036361 22.8568 -0.0114061 25.2577 0.0255003C22.3693 3.03823 19.3662 5.94024 16.4351 8.91218C12.659 12.6941 8.8984 16.4974 5.132 20.2891C5.08538 21.4565 5.13394 22.6278 5.1184 23.7971C9.9531 28.4784 14.6344 33.3229 19.4109 38.0663C20.287 38.9735 21.2116 39.834 22.0701 40.7586C19.7139 40.8421 17.3539 40.7741 14.9957 40.7955C12.8629 38.5112 10.5747 36.3706 8.3953 34.129C5.58459 31.3163 2.76027 28.5192 -0.048502 25.7066C-0.209725 25.5084 -0.499149 25.3492 -0.470012 25.0578C-0.504976 23.0474 -0.481667 21.0369 -0.493322 19.0265C-0.559365 18.5525 -0.120372 18.2748 0.153512 17.9698C5.5807 12.4863 11.0429 7.03578 16.4642 1.54449Z" fill="white"/>
                <path d="M35.2561 0.287671C35.563 -0.0833355 36.0855 0.0215582 36.5089 0.00407616C38.6243 0.0176733 40.7396 -0.027002 42.8549 0.0293289C35.9146 6.95026 29.0383 13.9353 22.098 20.8543C28.6945 27.5421 35.4192 34.1056 42.0235 40.7877C39.6169 40.7779 37.2024 40.8459 34.7996 40.7527C29.2772 35.4459 23.8908 29.9877 18.4248 24.6168C17.8984 25.0946 17.3992 25.5977 16.9039 26.1067C14.8895 26.0931 12.8772 26.1086 10.8648 26.0931C10.4297 26.1999 10.3908 25.7026 10.4161 25.4054C10.5171 25.1296 10.7541 24.9392 10.9464 24.7314C19.0522 16.5867 27.1522 8.43429 35.2561 0.287671Z" fill="white"/>
              </svg>
            </div>
            <span className="workspace-brand-name">KRAFZEN AI</span>
          </Link>

          <nav className="workspace-crumbs" aria-label="Breadcrumb">
            <Link href="/workspace/projects" className="crumb-link">Projects</Link>
            <span className="crumb-sep">/</span>
            <span className="crumb-current">
              {currentSession?.title || 'Untitled Session'}
              <span className="save-pill" title="Saved session record">
                <span className="save-dot"></span> {currentSession ? 'SESSION' : 'DRAFT'}
              </span>
            </span>
          </nav>
        </div>

        <div className="workspace-topbar-right">
          <button className="workspace-icon-btn" title="Preview previous saved image" aria-label="Previous image version" disabled={versionIndex<=0} onClick={()=>selectVersion(versionIndex-1)}>
            <Undo2 className="w-4 h-4" />
          </button>
          <button className="workspace-icon-btn" title="Preview next saved image" aria-label="Next image version" disabled={versionIndex<0||versionIndex>=assistantImageMessages.length-1} onClick={()=>selectVersion(versionIndex+1)}>
            <Redo2 className="w-4 h-4" />
          </button>
          <button 
            className="workspace-icon-btn" 
            title="Open review workflows" 
            aria-label="Open review workflows"
            onClick={() => setIsCommentSidebarOpen(true)}
          >
            <MessageCircle className="w-4 h-4" />
          </button>

          <button 
            className="workspace-share-btn"
            onClick={() => setIsShareModalOpen(true)}
          >
            <Share2 className="w-3.5 h-3.5" />
            Share
          </button>

          <button 
            className={`workspace-export-btn ${!lastImage ? 'opacity-50 cursor-not-allowed' : ''}`}
            onClick={handleDownloadImage}
            disabled={!lastImage}
            title="Download Image"
          >
            <ImageIcon className="w-3.5 h-3.5" />
            Image
          </button>

          <button 
            className={`workspace-export-btn ${!lastImage ? 'opacity-50 cursor-not-allowed' : ''}`}
            onClick={handleExport}
            disabled={!lastImage||exportBusy}
            title={`Convert image to ${outputFormat}`}
          >
            <Download className="w-3.5 h-3.5" />
            {exportBusy?"Converting…":outputFormat}
          </button>

          {/* Account Avatar + Dropdown */}
          <div ref={accountMenuRef} style={{ position: 'relative', marginLeft: '4px' }}>
            <button
              className="workspace-avatar"
              aria-label="Account menu"
              aria-expanded={showAccountMenu}
              onClick={() => setShowAccountMenu(v => !v)}
            >
              {user?.firstname?.[0] || user?.email?.[0]?.toUpperCase() || 'U'}
            </button>

            {showAccountMenu && (
              <div className="workspace-account-menu" role="menu">
                {/* User info */}
                <div className="wam-header">
                  <div className="wam-name">{user?.firstname ? `${user.firstname} ${user.lastname || ''}`.trim() : (user?.email?.split('@')[0] || 'User')}</div>
                  <div className="wam-email">{user?.email || ''}</div>
                </div>

                {/* Plan & requests */}
                <div className="wam-stats">
                  <div className="wam-stat-row wam-stat-plan">
                    <Shield size={14} />
                    <span>Plan:</span>
                    <span className="wam-plan-badge">{user?.subscription_plan?.toUpperCase() || 'FREE'}</span>
                    <span className="wam-plan-dot"></span>
                  </div>
                  <div className="wam-stat-row">
                    <Clock size={14} className="wam-icon-blue" />
                    <span>Access:</span>
                    <strong>{isTrial ? 'Subscription required' : 'Active paid plan'}</strong>
                  </div>
                  <div className="wam-stat-row">
                    <Clock size={14} className="wam-icon-blue" />
                    <span>Package requests:</span>
                    <strong>{currentRequests} {!isTrial ? `/ ${displayTotalRequests}` : ''}</strong>
                  </div>
                </div>

                {/* CTA */}
                <Link href="/pricing" className="wam-cta-btn" onClick={() => setShowAccountMenu(false)}>
                  {isTrial ? "GET STARTED" : "UPGRADE PLAN"}
                </Link>

                {/* Actions */}
                <div className="wam-actions">
                  <Link href="/workspace/settings" className="wam-action-row" onClick={() => setShowAccountMenu(false)}>
                    <Settings size={14} />
                    Account Settings
                  </Link>
                  <button className="wam-action-row wam-logout" onClick={() => { setShowAccountMenu(false); logout(); }}>
                    <LogOut size={14} />
                    Log out
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* ============ LEFT RAIL ============ */}
      <aside className="workspace-rail" aria-label="Sessions">
        <div className="workspace-rail-section">
          <button className="workspace-new-chat-btn" onClick={createNewChat}>
            <Plus className="w-3.5 h-3.5" />
            New design
            
          </button>
          <div className="workspace-rail-search">
            <Search className="w-3.5 h-3.5" />
            <input type="search" placeholder="Search designs…" aria-label="Search designs" value={designSearch} onChange={e=>setDesignSearch(e.target.value)} />
          </div>
        </div>

        <div className="workspace-rail-scroll custom-scrollbar">
          {(() => {
            const now = new Date();
            const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate());
            const yesterdayStart = new Date(todayStart.getTime() - 86400000);
            const groups: { label: string; items: typeof sessions }[] = [
              { label: 'Today', items: filteredSessions.filter(s => new Date(s.updated_at) >= todayStart) },
              { label: 'Yesterday', items: filteredSessions.filter(s => { const d = new Date(s.updated_at); return d >= yesterdayStart && d < todayStart; }) },
              { label: 'Earlier', items: filteredSessions.filter(s => new Date(s.updated_at) < yesterdayStart) },
            ].filter(g => g.items.length > 0);
            if (groups.length === 0) return <p className="px-3 text-xs text-gray-400">{designSearch ? 'No matching designs' : 'No saved designs'}</p>;
            return groups.map(group => (
              <React.Fragment key={group.label}>
                <div className="workspace-rail-group-label">{group.label} <span className="count">{group.items.length}</span></div>
                {group.items.map(sess => (
                  <div
                    key={sess.id}
                    onClick={() => setCurrentSessionId(sess.id)}
                    className={`workspace-chat-item ${currentSessionId === sess.id ? 'active' : ''}`}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <div className="ci-title" style={{ flex: 1 }}>{sess.title}</div>
                      <button
                        className="workspace-chat-item-delete"
                        title="Delete session"
                        onClick={(e) => { e.stopPropagation(); if(window.confirm('Delete this saved design session?')) void deleteSession(sess.id); }}
                        aria-label="Delete session"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <div className="ci-meta">
                      <span className={`ci-status ${currentSessionId === sess.id ? 'editing' : 'ready'}`}>
                        {currentSessionId === sess.id ? 'EDITING' : 'READY'}
                      </span>
                      <span>·</span>
                      <span>{formatDate(sess.updated_at)}</span>
                    </div>
                  </div>
                ))}
              </React.Fragment>
            ));
          })()}
        </div>

        <div className="workspace-rail-foot">
          <div className="workspace-quota-wrap">
            <div className="workspace-quota-info">
              <span>{isTrial ? 'Paid subscription required' : `${plan.charAt(0).toUpperCase() + plan.slice(1)} requests`}</span>
              <strong>{currentRequests} / {totalRequests.toLocaleString()}</strong>
            </div>
            <div className="workspace-quota-bar">
              <div 
                className="workspace-quota-progress" 
                style={{ width: `${requestsPercentage}%`, background: requestsPercentage < 20 ? 'var(--red-500)' : 'var(--cyan-400)' }}
              ></div>
            </div>
          </div>
          <Link href="/pricing" style={{ color: "var(--cyan-400)", fontWeight: 600, fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Upgrade Plan</Link>
        </div>
      </aside>

      {/* ============ CANVAS ============ */}
      <main className="workspace-canvas-wrap" id="main-canvas" role="main">
        <div className="workspace-canvas-toolbar" role="toolbar" aria-label="Canvas tools">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <div className="workspace-tool-group" role="group" aria-label="View modes">
              <button 
                className={`workspace-tool-btn ${canvasViewMode === '2d' ? 'active' : ''}`} 
                onClick={() => setCanvasViewMode('2d')}
                title="2D Floorplan" 
                aria-label="2D Floorplan"
              >
                <LayoutGrid className="w-4 h-4" />
              </button>
              <Link className="workspace-tool-btn" href="/workspace/models" title="Open IFC 3D viewer" aria-label="Open IFC 3D viewer"><Box className="w-4 h-4"/></Link>
              <button 
                className={`workspace-tool-btn ${canvasViewMode === 'code' ? 'active' : ''}`} 
                onClick={() => setCanvasViewMode('code')}
                title="Saved message details" 
                aria-label="Saved message details"
              >
                <Code2 className="w-4 h-4" />
              </button>
              <button 
                className={`workspace-tool-btn ${canvasViewMode === 'chat' ? 'active' : ''}`} 
                onClick={() => setCanvasViewMode('chat')}
                title="Chat view" 
                aria-label="Chat view"
              >
                <MessageSquare className="w-4 h-4" />
              </button>
            </div>
            <div className="workspace-tool-group" role="group" aria-label="Tools">
              <button 
                className={`workspace-tool-btn ${activeTab === 'layers' ? 'active' : ''}`} 
                onClick={() => setActiveTab('layers')}
                title="Drawing layer information" 
                aria-label="Drawing layer information"
              >
                <LayoutGrid className="w-4 h-4 opacity-70" />
              </button>
              <button className="workspace-tool-btn" title="Download Image" aria-label="Download Image" onClick={handleDownloadImage} disabled={!lastImage}>
                <ImageIcon className="w-4 h-4" />
              </button>
              <button className="workspace-tool-btn" title="Export DXF" aria-label="Export DXF" onClick={handleDxfExport} disabled={!lastImage||exportBusy}>
                <Download className="w-4 h-4" />
              </button>
              <button 
                className="workspace-tool-btn" 
                title="Edit Design" 
                aria-label="Edit Design"
                onClick={() => promptInputRef.current?.focus()}
              >
                <FileEdit className="w-4 h-4" />
              </button>
            </div>
          </div>

          <div className="workspace-zoom-pill" role="group" aria-label="Zoom">
            <button title="Zoom out" aria-label="Zoom out" disabled={!lastImage||canvasViewMode!=='2d'||zoom<=50} onClick={()=>setZoom(z=>Math.max(50,z-25))}>−</button>
            <span className="zoom-val">{zoom}%</span>
            <button title="Zoom in" aria-label="Zoom in" disabled={!lastImage||canvasViewMode!=='2d'||zoom>=200} onClick={()=>setZoom(z=>Math.min(200,z+25))}>+</button>
          </div>
        </div>


        <div className="workspace-canvas-body">
          {messages.length === 0 ? (
            <div className="workspace-empty-stage visible" id="emptyStage">
              <div className="workspace-empty-eyebrow">
                <Plus className="w-2.5 h-2.5" strokeWidth={3} />
                NEW DESIGN
              </div>
              <h1 className="workspace-empty-h1">What do you want to draw today?</h1>
              <p className="workspace-empty-sub">Speak or type a design brief. AI previews require review; use the CAD Room for measured geometry and Compliance for traceable checks.</p>
              <div className="workspace-empty-grid">
                <button className="workspace-empty-card" onClick={() => setInputValue("draw a 12 ft × 10 ft kitchen")}>
                  <div className="ec-cmd">$ draw 12×10 kitchen</div>
                  <div className="ec-text">with a door on the right and a window over the sink</div>
                </button>
                <button className="workspace-empty-card" onClick={() => setInputValue("create a 15 ft × 12 ft bedroom")}>
                  <div className="ec-cmd">$ create 15×12 bedroom</div>
                  <div className="ec-text">with two windows and a closet on the south wall</div>
                </button>
                <button className="workspace-empty-card" onClick={() => setInputValue("draw a 10 ft × 8 ft bathroom")}>
                  <div className="ec-cmd">$ draw 10×8 bathroom</div>
                  <div className="ec-text">with a door on the left; review accessibility separately</div>
                </button>
                <button className="workspace-empty-card" onClick={() => setInputValue("draw a 12 ft × 10 ft garage")}>
                  <div className="ec-cmd">$ draw 12×10 garage</div>
                  <div className="ec-text">single-car with overhead door and side access</div>
                </button>
              </div>
            </div>
          ) : canvasViewMode === 'chat' ? (
            <div className="workspace-chat-view-container custom-scrollbar">
              <div className="workspace-chat-view-inner">
                {hasMoreMessages && (
                  <div className="flex justify-center my-3">
                    <Button
                      variant="outline"
                      size="sm"
                      className="text-xs bg-zinc-900 border-white/10 text-cyan-400 hover:bg-zinc-800 hover:text-cyan-300 rounded-full px-4 py-1.5 transition-all shadow-md"
                      onClick={() => loadMoreMessages()}
                    >
                      Load older messages
                    </Button>
                  </div>
                )}
                {displayMessages.map((message, index) => (
                  <div
                    key={`${message.id}-${message.role}-${index}`}
                    className={`workspace-chat-message-row ${message.role === 'user' ? 'user-row' : 'assistant-row'}`}
                  >
                    <Avatar className="w-8 h-8 shrink-0">
                      <AvatarFallback className={message.role === 'user' ? 'bg-white text-black font-bold' : 'bg-zinc-800 text-cyan-400 border border-white/10'}>
                        {message.role === 'user' ? (
                          (user?.firstname?.[0] || user?.email?.[0]?.toUpperCase() || "U")
                        ) : (
                          <ChevronsLeft className="w-5 h-5 stroke-[3px]" />
                        )}
                      </AvatarFallback>
                    </Avatar>

                    <div className={`workspace-chat-message-bubble ${message.role === 'user' ? 'user-bubble' : 'assistant-bubble'}`}>
                      {message.content && !message.imageUrl && !message.content.trim().startsWith("To draw a") && (
                        <p className="text-sm leading-relaxed whitespace-pre-wrap mb-2">{message.content}</p>
                      )}

                      {message.imageUrl && (
                        <div className="mt-2 space-y-2">
                          <div className="relative group/drawing overflow-hidden rounded-lg border border-white/10">
                            <Dialog>
                              <DialogTrigger asChild>
                                <div className="relative cursor-pointer">
                                  <img
                                    src={message.imageUrl}
                                    alt="Generated content"
                                    className="w-full h-auto object-cover transition-transform duration-300 group-hover/drawing:scale-102"
                                    loading="lazy"
                                  />
                                  <div className="absolute inset-0 bg-black/0 group-hover/drawing:bg-black/20 transition-all flex items-center justify-center opacity-0 group-hover/drawing:opacity-100">
                                    <Search className="text-white w-6 h-6 drop-shadow-lg" />
                                  </div>
                                </div>
                              </DialogTrigger>
                              <DialogContent className="sm:max-w-[80vw] w-[80vw] max-h-[85vh] p-0 bg-zinc-950/95 border-white/10 shadow-2xl flex flex-col items-center justify-center" aria-describedby={undefined}>
                                <DialogTitle className="sr-only">Expanded Design Image</DialogTitle>
                                <div className="relative w-full h-full flex items-center justify-center p-6 overflow-auto">
                                  <img
                                    src={message.imageUrl}
                                    alt="Full size design"
                                    className="max-w-full max-h-[70vh] object-contain rounded-md shadow-2xl border border-white/10"
                                  />
                                  <Button
                                    size="sm"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleDownloadMessageImage(message.imageUrl!);
                                    }}
                                    className="absolute bottom-4 right-4 gap-2 bg-zinc-900/90 border border-white/10 hover:bg-zinc-800 text-white shadow-lg"
                                  >
                                    <Download className="w-4 h-4" /> Download
                                  </Button>
                                </div>
                              </DialogContent>
                            </Dialog>

                            {/* Feedback overlay */}
                            {message.role === 'assistant' && (
                              <div 
                                className={`absolute top-2 right-2 flex items-center gap-1 z-20 bg-zinc-950/80 backdrop-blur-sm border border-white/10 p-1 rounded-md shadow-lg transition-opacity duration-200 ${message.feedback?.reaction ? 'opacity-100' : 'opacity-0 group-hover/drawing:opacity-100'}`}
                                onClick={(e) => e.stopPropagation()}
                              >
                                {message.role === 'assistant' && (
                                  <>
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      disabled={Boolean(suggestionDecisions[message.id])}
                                      className={`text-xs h-7 px-2 hover:bg-white/10 ${suggestionDecisions[message.id] === 'accepted' ? 'text-emerald-400' : 'text-gray-400 hover:text-white'}`}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        void handleSuggestionDecision(message.id, 'accepted');
                                      }}
                                      title="Accept AI suggestion"
                                      aria-label="Accept AI suggestion"
                                    >
                                      <Check className="w-3.5 h-3.5 mr-1" />
                                      {suggestionDecisions[message.id] === 'accepted' ? 'Accepted' : 'Accept'}
                                    </Button>
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      disabled={Boolean(suggestionDecisions[message.id])}
                                      className={`text-xs h-7 px-2 hover:bg-white/10 ${suggestionDecisions[message.id] === 'rejected' ? 'text-amber-400' : 'text-gray-400 hover:text-white'}`}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        void handleSuggestionDecision(message.id, 'rejected');
                                      }}
                                      title="Reject AI suggestion"
                                      aria-label="Reject AI suggestion"
                                    >
                                      <X className="w-3.5 h-3.5 mr-1" />
                                      {suggestionDecisions[message.id] === 'rejected' ? 'Rejected' : 'Reject'}
                                    </Button>
                                    {suggestionErrors[message.id] && (
                                      <span role="alert" className="text-[10px] text-red-300 px-1">
                                        {suggestionErrors[message.id]}
                                      </span>
                                    )}
                                  </>
                                )}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className={`text-xs gap-1.5 h-7 w-7 p-0 hover:bg-white/10 ${message.feedback?.reaction === 'up' ? 'text-emerald-400 hover:text-emerald-300' : 'text-gray-400 hover:text-white'}`}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onMessageFeedback(message.id, 'up');
                                  }}
                                  title="Good result"
                                >
                                  <ThumbsUp className="w-3.5 h-3.5" />
                                </Button>
                                <Popover open={feedbackPopoverMessageId === message.id} onOpenChange={(open) => { if (open) setFeedbackPopoverMessageId(message.id); else { setFeedbackPopoverMessageId(null); setFeedbackReason(""); } }}>
                                  <PopoverTrigger asChild>
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      className={`text-xs gap-1.5 h-7 w-7 p-0 hover:bg-white/10 ${message.feedback?.reaction === 'down' ? 'text-amber-400 hover:text-amber-300' : 'text-gray-400 hover:text-white'}`}
                                      title="Poor result"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      <ThumbsDown className="w-3.5 h-3.5" />
                                    </Button>
                                  </PopoverTrigger>
                                  <PopoverContent className="w-72 bg-zinc-900 border border-white/10 text-gray-100 p-3" align="end" onClick={(e) => e.stopPropagation()}>
                                    <p className="text-xs text-gray-400 mb-2">Optional: why wasn&apos;t this helpful?</p>
                                    <textarea
                                      placeholder="e.g. wrong layout, missing elements..."
                                      value={feedbackReason}
                                      onChange={(e) => setFeedbackReason(e.target.value)}
                                      className="w-full min-h-[72px] rounded-md bg-black/40 border border-white/10 text-sm text-gray-100 placeholder:text-gray-500 p-2 resize-none focus:outline-none focus:ring-1 focus:ring-white/20"
                                      rows={3}
                                    />
                                    <Button
                                      size="sm"
                                      className="w-full mt-2 bg-white/10 hover:bg-white/20 text-gray-100"
                                      onClick={async (e) => {
                                        e.stopPropagation();
                                        await onMessageFeedback(message.id, 'down', feedbackReason.trim() || undefined);
                                        setFeedbackPopoverMessageId(null);
                                        setFeedbackReason("");
                                      }}
                                    >
                                      Submit feedback
                                    </Button>
                                  </PopoverContent>
                                </Popover>
                              </div>
                            )}
                          </div>

                          <div className="flex flex-row items-center justify-end gap-2 w-full flex-wrap sm:flex-nowrap pt-1">
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={designDownload !== null}
                              className="text-xs text-gray-400 border-white/10 hover:bg-white/5 hover:text-white gap-2 flex-1 sm:flex-none justify-center disabled:opacity-50 h-8"
                              onClick={async () => {
                                if (designDownload !== null) return;
                                setDesignDownload({ kind: 'dxf', messageId: message.id });
                                try {
                                  const supabase = createClient();
                                  const { data: { session } } = await supabase.auth.getSession();
                                  const token = session?.access_token;

                                  const blob = await downloadDxf(message.imageUrl!, message.content, token,message.id);
                                  const url = window.URL.createObjectURL(blob);
                                  const link = document.createElement('a');
                                  link.href = url;
                                  link.download = `plan-${new Date().getTime()}.dxf`;
                                  document.body.appendChild(link);
                                  link.click();
                                  document.body.removeChild(link);
                                  window.URL.revokeObjectURL(url);
                                } catch (e) {
                                  console.error("DXF Download error:", e);
                                  alert("Failed to download DXF. Please try again.");
                                } finally {
                                  setDesignDownload(null);
                                }
                              }}
                            >
                              {designDownload?.messageId === message.id && designDownload?.kind === 'dxf' ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <Download className="w-3 h-3" />
                              )}
                              <span>
                                {designDownload?.messageId === message.id && designDownload?.kind === 'dxf' ? 'Generating DXF...' : 'Download DXF'}
                              </span>
                            </Button>

                            <Button
                              variant="outline"
                              size="sm"
                              disabled={designDownload !== null}
                              className="text-xs text-gray-400 border-white/10 hover:bg-white/5 hover:text-white gap-2 flex-1 sm:flex-none justify-center disabled:opacity-50 h-8"
                              onClick={async () => {
                                if (designDownload !== null) return;
                                setDesignDownload({ kind: 'dwg', messageId: message.id });
                                try {
                                  const supabase = createClient();
                                  const { data: { session } } = await supabase.auth.getSession();
                                  const token = session?.access_token;

                                  const blob = await downloadDesignFile(
                                    message.imageUrl!,
                                    'dwg',
                                    message.content,
                                    token,
                                    undefined,
                                    message.id
                                  );
                                  const url = window.URL.createObjectURL(blob);
                                  const link = document.createElement('a');
                                  link.href = url;
                                  link.download = `plan-${new Date().getTime()}.dwg`;
                                  document.body.appendChild(link);
                                  link.click();
                                  document.body.removeChild(link);
                                  window.URL.revokeObjectURL(url);
                                } catch (e) {
                                  console.error("DWG Download error:", e);
                                  alert("Failed to download DWG.");
                                } finally {
                                  setDesignDownload(null);
                                }
                              }}
                            >
                              {designDownload?.messageId === message.id && designDownload?.kind === 'dwg' ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <Download className="w-3 h-3" />
                              )}
                              <span>
                                {designDownload?.messageId === message.id && designDownload?.kind === 'dwg' ? 'Generating DWG...' : 'Download DWG'}
                              </span>
                            </Button>

                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-xs text-gray-400 hover:text-white hover:bg-white/5 gap-2 flex-1 sm:flex-none justify-center h-8"
                              onClick={() => handleDownloadMessageImage(message.imageUrl!)}
                            >
                              <Download className="w-3 h-3" />
                              <span>Download Image</span>
                            </Button>
                          </div>

                          {message.compliance && (
                            <ComplianceStrip data={message.compliance} projectName={currentSession?.title || "Workspace"} />
                          )}
                        </div>
                      )}

                      <span className="text-[10px] opacity-70 mt-2 block text-right font-mono">
                        {message.timestamp ? new Date(message.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}
                      </span>
                    </div>
                  </div>
                ))}

                {isLoading && (
                  <div className="workspace-chat-message-row assistant-row">
                    <Avatar className="w-8 h-8 border border-white/10 shrink-0">
                      <AvatarFallback className="bg-zinc-800 text-cyan-400 border border-white/10">
                        <ChevronsLeft className="w-5 h-5 stroke-[3px]" />
                      </AvatarFallback>
                    </Avatar>
                    <div className="workspace-chat-message-bubble assistant-bubble">
                      <div className="flex space-x-2 items-center">
                        <span className="text-xs text-gray-400 mr-2">Generating...</span>
                        <div className="h-2 w-2 bg-cyan-400 rounded-full animate-bounce [animation-delay:-0.3s]"></div>
                        <div className="h-2 w-2 bg-cyan-400 rounded-full animate-bounce [animation-delay:-0.15s]"></div>
                        <div className="h-2 w-2 bg-cyan-400 rounded-full animate-bounce"></div>
                      </div>
                    </div>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>
            </div>
          ) : (
            <>
              <div className={`workspace-drawing-frame ${canvasViewMode}`} id="drawingFrame">
                {lastImage ? (
                  <>
                    {canvasViewMode === '2d' && (
                      isNativePreview&&nativeBounds&&nativeEvidence?(
                        <svg role="img" aria-label="Native measured CAD drawing" className="workspace-drawing-svg" viewBox={`${nativeBounds[0]} ${-nativeBounds[3]} ${nativeBounds[2]-nativeBounds[0]} ${nativeBounds[3]-nativeBounds[1]}`} style={{transform:`scale(${zoom/100})`,background:"#081522"}}>
                          {nativeEvidence.layers.filter(l=>!hiddenCadLayers.includes(l.name)).map(layer=><g key={layer.name} data-cad-layer={layer.name} stroke={layer.name==="DOORS"?"#86efac":layer.name==="WINDOWS"?"#93c5fd":"#67e8f9"} fill="none" strokeWidth={Math.max(nativeBounds[2]-nativeBounds[0],nativeBounds[3]-nativeBounds[1])/350}>
                            {layer.shapes?.map((shape,i)=><g key={shape.handle||i} data-entity-handle={shape.handle} onClick={()=>setSelectedEntityHandle(shape.handle||"")} stroke={selectedEntityHandle&&selectedEntityHandle===shape.handle?"#fbbf24":undefined} style={{cursor:shape.handle?"crosshair":undefined}}>{shape.kind==="poly"?(shape.closed?<polygon key={shape.handle||i} points={shape.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>:<polyline key={shape.handle||i} points={shape.points.map(p=>p[0]+","+(-p[1])).join(" ")}/>):shape.kind==="circle"?<circle key={shape.handle||i} cx={shape.center[0]} cy={-shape.center[1]} r={shape.radius}/>:<text key={shape.handle||i} x={shape.point[0]} y={-shape.point[1]} fontSize={shape.height} transform={`rotate(${-shape.rotation} ${shape.point[0]} ${-shape.point[1]})`} stroke="none" fill="#cbd5e1">{shape.text}</text>}</g>)}
                          </g>)}
                        </svg>
                      ):<img src={lastImage} alt="Generated raster design preview" className="workspace-drawing-svg" style={{objectFit:'contain',transform:`scale(${zoom/100})`}} />
                    )}
                    {canvasViewMode === 'code' && (
                      <div className="w-full h-full p-6 overflow-auto text-sm text-gray-200 space-y-3">
                        <h2 className="font-semibold">Saved design message</h2>
                        <p className="whitespace-pre-wrap break-words">{activeMessage?.content||"No saved message text."}</p>
                        <p>{nativeEvidence?nativeEvidence.limitations:"Source: generated raster. No verified entity coordinates, layer inventory or measured dimensions."}</p>
                        <Link className="underline" href="/workspace/cad">Open measured CAD tools</Link>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="flex flex-col items-center gap-4 text-white/40">
                    <LayoutGrid className="w-12 h-12" />
                    <p className="text-sm font-medium">{isLoading?'Generating…':'No generated drawing for this design. Switch to chat to read messages.'}</p>
                  </div>
                )}
              </div>

              {/* Floating Feedback Overlay in 2D/3D Mode */}
              {canvasViewMode === '2d' && activeMessage && (
                <div 
                  className="absolute top-4 right-4 flex items-center gap-1.5 z-20 bg-zinc-950/85 backdrop-blur-sm border border-white/15 p-1 rounded-md shadow-lg"
                  onClick={(e) => e.stopPropagation()}
                >
                  <Button
                    variant="ghost"
                    size="sm"
                    className={`text-xs gap-1.5 h-8 w-8 p-0 hover:bg-white/10 ${activeMessage.feedback?.reaction === 'up' ? 'text-emerald-400 hover:text-emerald-300' : 'text-gray-400 hover:text-white'}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onMessageFeedback(activeMessage.id, 'up');
                    }}
                    title="Good result"
                  >
                    <ThumbsUp className="w-4 h-4" />
                  </Button>
                  <Popover open={feedbackPopoverMessageId === `canvas-${activeMessage.id}`} onOpenChange={(open) => { if (open) setFeedbackPopoverMessageId(`canvas-${activeMessage.id}`); else { setFeedbackPopoverMessageId(null); setFeedbackReason(""); } }}>
                    <PopoverTrigger asChild>
                      <Button
                        variant="ghost"
                        size="sm"
                        className={`text-xs gap-1.5 h-8 w-8 p-0 hover:bg-white/10 ${activeMessage.feedback?.reaction === 'down' ? 'text-amber-400 hover:text-amber-300' : 'text-gray-400 hover:text-white'}`}
                        title="Poor result"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <ThumbsDown className="w-4 h-4" />
                      </Button>
                    </PopoverTrigger>
                    <PopoverContent className="w-72 bg-zinc-900 border border-white/10 text-gray-100 p-3 shadow-2xl" align="end" onClick={(e) => e.stopPropagation()}>
                      <p className="text-xs text-gray-400 mb-2">Optional: why wasn&apos;t this helpful?</p>
                      <textarea
                        placeholder="e.g. wrong layout, missing elements..."
                        value={feedbackReason}
                        onChange={(e) => setFeedbackReason(e.target.value)}
                        className="w-full min-h-[72px] rounded-md bg-black/40 border border-white/10 text-sm text-gray-100 placeholder:text-gray-500 p-2 resize-none focus:outline-none focus:ring-1 focus:ring-white/20"
                        rows={3}
                      />
                      <Button
                        size="sm"
                        className="w-full mt-2 bg-white/10 hover:bg-white/20 text-gray-100"
                        onClick={async (e) => {
                          e.stopPropagation();
                          await onMessageFeedback(activeMessage.id, 'down', feedbackReason.trim() || undefined);
                          setFeedbackPopoverMessageId(null);
                          setFeedbackReason("");
                        }}
                      >
                        Submit feedback
                      </Button>
                    </PopoverContent>
                  </Popover>
                </div>
              )}
            </>
          )}

          {/* Conversation thread overlay */}
          {canvasViewMode !== 'chat' && (messages.length > 0 || isLoading) && (
            isChatOverlayCollapsed ? (
              <button 
                type="button"
                className="workspace-thread-toggle-btn"
                onClick={() => setIsChatOverlayCollapsed(false)}
                title="Expand chat overlay"
                aria-label="Expand chat overlay"
              >
                <MessageSquare className="w-5 h-5 text-cyan-400" />
                <span className="toggle-badge">{messages.length}</span>
              </button>
            ) : (
              <div className="workspace-thread" id="thread">
                <div className="workspace-thread-header">
                  <div className="flex items-center gap-1.5">
                    <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                    <span className="font-mono text-[10px] font-bold tracking-wider text-gray-300">CHAT OVERLAY</span>
                  </div>
                  <button 
                    type="button"
                    className="workspace-thread-minimize-btn"
                    onClick={() => setIsChatOverlayCollapsed(true)}
                    title="Minimize"
                    aria-label="Minimize chat overlay"
                  >
                    <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.5" d="M19 9l-7 7-7-7" /></svg>
                  </button>
                </div>

                <div ref={threadMessagesRef} className="workspace-thread-messages custom-scrollbar">
                  {hasMoreMessages && (
                    <div className="flex justify-center my-2">
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-[10px] bg-zinc-900 border-white/10 text-cyan-400 hover:bg-zinc-800 hover:text-cyan-300 rounded-full px-3 py-1 transition-all"
                        onClick={() => loadMoreMessages()}
                      >
                        Load older messages
                      </Button>
                    </div>
                  )}
                  {displayMessages.map((msg, index) => (
                    <div 
                      key={`${msg.id}-${msg.role}-${index}`}
                      className={`workspace-msg ${msg.role === 'user' ? 'user' : 'assistant'} ${selectedMessageId === msg.id ? 'active border-cyan-400 bg-cyan-400/[0.03]' : ''}`}
                      onClick={() => {
                        if (msg.imageUrl) {
                          setSelectedMessageId(msg.id);
                          setCanvasViewMode('2d');
                        }
                      }}
                      style={{ cursor: msg.imageUrl ? 'pointer' : 'default' }}
                    >
                      <div className="msg-meta">
                        <span className="role-dot"></span>
                        <span>{msg.role === 'user' ? 'YOU' : 'KRAFZEN'}</span>
                        <span>·</span>
                        <span>{msg.timestamp ? new Date(msg.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '14:32'}</span>
                        {msg.role === 'assistant' && <span className="msg-duration">· 3.2s</span>}
                      </div>
                      {msg.content && !msg.imageUrl && !msg.content.trim().startsWith("To draw a") && (
                        <p className={`text-sm leading-relaxed whitespace-pre-wrap ${msg.imageUrl ? 'mb-2' : ''}`}>{msg.content}</p>
                      )}
                      {msg.imageUrl && (
                        <div className="relative group rounded-lg overflow-hidden border border-white/10 mt-1 max-w-[200px]">
                          <img
                            src={msg.imageUrl}
                            alt="Generated content"
                            className="w-full h-auto object-cover"
                            loading="lazy"
                          />
                        </div>
                      )}
                      {msg.compliance && (
                        <ComplianceStrip data={msg.compliance} projectName={currentSession?.title || "Workspace"} />
                      )}
                    </div>
                  ))}
                  {isLoading && (
                    <div className="workspace-msg assistant">
                      <div className="msg-meta">
                        <span className="role-dot"></span>
                        <span>KRAFZEN</span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-xs font-medium opacity-70">Generating design...</span>
                        <div className="flex items-center gap-1.5 py-1">
                          <span className="w-1 h-1 bg-cyan-400 rounded-full animate-dots-bounce" style={{ animationDelay: '0s' }}></span>
                          <span className="w-1 h-1 bg-cyan-400 rounded-full animate-dots-bounce" style={{ animationDelay: '0.2s' }}></span>
                          <span className="w-1 h-1 bg-cyan-400 rounded-full animate-dots-bounce" style={{ animationDelay: '0.4s' }}></span>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )
          )}
        </div>

        <div className="workspace-canvas-footer">
          <div className="stats">
            <span>Area: <strong>{typeof measured?.interior_clear_area_m2==='number'?measured.interior_clear_area_m2.toFixed(2)+' m² clear':lastImage?'Not measured':'--'}</strong></span>
            <span>Perimeter: <strong>{measured?.exterior_width_m!==undefined&&measured.exterior_length_m!==undefined?(2*(measured.exterior_width_m+measured.exterior_length_m)).toFixed(2)+' m exterior':lastImage?'Not measured':'--'}</strong></span>
            <span>Walls: <strong>{measured?.wall_thickness_m!==undefined?measured.wall_thickness_m.toFixed(3)+' m thick':lastImage?'Not verified':'--'}</strong></span>
            <span>Openings: <strong>{measured?.openings?measured.openings.length+' specified':lastImage?'Not verified':'--'}</strong></span>
          </div>
          <div className="compliance">
            <span className="dot"></span>
            {activeMessage?.compliance ? 'Screening only · '+activeMessage.compliance.status_label : 'Compliance not established'}
          </div>
        </div>

      </main>

      {/* ============ RIGHT PANEL ============ */}
      <aside className="workspace-right" aria-label="Parameters">
        <div className="workspace-right-tabs" role="tablist">
          <button 
            className={`workspace-right-tab ${activeTab === 'parameters' ? 'active' : ''}`} 
            onClick={() => setActiveTab('parameters')}
          >
            Parameters
          </button>
          <button 
            className={`workspace-right-tab ${activeTab === 'layers' ? 'active' : ''}`} 
            onClick={() => setActiveTab('layers')}
          >
            Layers
          </button>
          <button 
            className={`workspace-right-tab ${activeTab === 'history' ? 'active' : ''}`} 
            onClick={() => setActiveTab('history')}
          >
            History
          </button>
        </div>

        <div className="workspace-right-scroll custom-scrollbar">
          {activeTab === 'parameters' && (
            <div className="workspace-param-group space-y-3 text-sm">
              <div className="workspace-param-group-head"><span className="workspace-param-group-title">Design settings</span></div>
              <p>Saved design: {currentSession?.title||"New design"}</p>
              <p className="text-xs text-gray-400">State explicit units and design requirements in your prompt. Project metadata, scale and measured geometry are managed in the linked project and CAD tools.</p>
              <Link className="underline" href="/workspace/projects">Manage projects</Link>
              <p className="text-xs text-gray-400">Measured CAD in this workspace: <code>room Kitchen width 12 ft length 10 ft wall 200 mm; door south at 1 m width 900 mm</code>. Select the saved drawing and type <code>/edit set width to 6 m</code> to save a revision.</p>
              <p className="text-xs text-gray-400">Ask about a file already saved in this project: <code>/drawing inspect "plan.dxf"</code> or <code>/model count IfcWall in "model.ifc"</code>. Use the exact filename; answers cite the stored source and its revision.</p>
              <p className="text-xs text-gray-400">Open an existing imported DXF: <code>/open "plan.dxf"</code>. Add a note: <code>/entity text "Review required" at 1 1 height 0.2 drawing units layer "NOTES"</code>. The original file stays unchanged.</p>
              <details className="text-xs text-gray-400">
                <summary className="cursor-pointer">More native drawing commands (explicit drawing units)</summary>
                <p><code>/entity rectangle from 0 0 to 4 3 drawing units layer "GEOMETRY"</code></p>
                <p><code>/entity arc at 2 2 radius 1 from 45 to 135 degrees drawing units layer "ARCS"</code></p>
                <p><code>/entity polyline closed from 0 0 to 3 0 to 1 2 drawing units layer "GEOMETRY"</code></p>
                <p>Select a line handle before using <code>/entity offset line HANDLE by 0.5 drawing units</code> or <code>/entity set line HANDLE from 0 0 to 5 0 drawing units</code>. Positive offset is left of the directed line.</p>
                <p>Select a text handle before using <code>/entity replace text HANDLE with "Revised"</code>. These operations create new saved revisions and do not certify engineering accuracy.</p>
              </details>
              <p className="text-xs text-gray-400">Multi-room CAD: <code>layout Office; room A at x 0 m y 0 m width 5 m length 4 m wall 200 mm; room B at x 5 m y 0 m width 4 m length 4 m wall 200 mm</code>. Select the layout and enter <code>/ifc height 2.8 m</code> to save an IFC model in BIM Models.</p>
              <p className="text-xs text-gray-400">Concept IFC components: select a measured layout and enter <code>/ifc height 2.8 m; walls; column C1 at x 1 m y 1 m z 0 m width 300 mm length 300 mm height 2.8 m; pipe P1 from x 0 m y 1 m z 2 m along +x length 4 m diameter 50 mm wall 2 mm</code>. Beam and slab use the column syntax; duct uses width, height and wall instead of diameter. These are explicitly positioned solids, not engineered structural or MEP designs.</p>
              <p className="text-xs text-gray-400">Engineering calculations with explicit assumptions: <code>/calc beam span 6 m udl 10 kN/m E 200 GPa I 0.0003 m4</code> or <code>/calc pipe length 20 m inside diameter 50 mm flow 1 L/s density 998 kg/m3 darcy 0.02</code>. For rectangular ducts use <code>/calc duct length 10 m inside width 400 mm height 200 mm flow 200 L/s density 1.2 kg/m3 darcy 0.02</code>. Results are limited concept calculations and require qualified review.</p>
              <div className="workspace-param-label">Raster conversion format</div>
              <div className="workspace-seg" role="group" aria-label="Raster conversion format">
                {(['DXF','DWG'] as const).map(format=><button key={format} type="button" className={`workspace-seg-btn ${outputFormat===format?'active':''}`} aria-pressed={outputFormat===format} onClick={()=>setOutputFormat(format)}>{format}</button>)}
              </div>
              <p className="text-xs text-gray-400">Raster conversion is not independently measured geometry. Native RVT export is unavailable.</p>
              <Link className="underline block" href="/workspace/exports">Saved drawing exports</Link>
              <Link className="underline block" href="/workspace/cad">Measured CAD Room</Link>
              <Link className="underline block" href="/workspace/compliance">Traceable code assessments</Link>
            </div>
          )}
          {activeTab === 'layers' && (
            <div className="workspace-param-group space-y-3 text-sm">
              <h2 className="font-semibold">Drawing layers</h2>
              {evidenceLoading&&<p role="status">Reading saved drawing evidence…</p>}
              {evidenceError&&<p role="alert" className="text-red-300">{evidenceError}</p>}
              {currentEvidence?.layers.length ? <>
                <p className="text-xs text-amber-300">{currentEvidence.limitations}</p>
                {nativeEvidence&&<div className="space-y-1 text-xs">
                  <p>Drawing units (INSUNITS): {nativeEvidence.insunits??"unspecified"}. Click an entity on the canvas to select its handle.</p>
                  <label>Selected entity <select className="w-full bg-slate-900 rounded p-1" aria-label="Selected CAD entity" value={selectedEntityHandle} onChange={e=>setSelectedEntityHandle(e.target.value)}><option value="">Choose entity</option>{nativeEvidence.layers.flatMap(l=>(l.shapes||[]).filter(shape=>shape.handle).map(shape=><option key={shape.handle} value={shape.handle}>{shape.handle} · {l.name} · {shape.kind}</option>))}</select></label>
                  {selectedEntityHandle&&<p>Handle {selectedEntityHandle}. In the existing prompt use <code>/entity copy {selectedEntityHandle} by 1 0 drawing units</code> or <code>/entity delete {selectedEntityHandle}</code> to save a new revision.</p>}
                </div>}

                <div className="space-y-1" aria-label="Actual export layer inventory">{currentEvidence.layers.map(layer=><div key={layer.name} className="flex justify-between gap-2 text-xs"><label className="flex gap-1 items-center">{nativeEvidence&&<input type="checkbox" aria-label={layer.name} checked={!hiddenCadLayers.includes(layer.name)} onChange={e=>{const checked=e.currentTarget.checked;setHiddenCadLayers(old=>checked?old.filter(n=>n!==layer.name):[...old,layer.name]);}}/>}{layer.name}</label><span>{layer.entity_count} entities</span></div>)}</div>
              </>:<p>{currentEvidence?.limitations||"Generated images contain pixels, not an independently verified CAD layer inventory. Inspect actual imported or measured CAD geometry."}</p>}
              <Link href="/workspace/reviews" className="underline">Review source drawings</Link>
              <Link href="/workspace/models" className="underline block">Inspect IFC geometry</Link>
            </div>
          )}

          {activeTab === 'history' && (
            <div className="workspace-param-group">
              <div className="workspace-param-group-head">
                <span className="workspace-param-group-title">Design History</span>
                <span className="workspace-param-group-tag">{messages.filter(m => m.imageUrl).length}</span>
              </div>
              <div className="space-y-3">
                {messages.filter(m => m.imageUrl).length === 0 ? (
                  <p className="text-[11px] text-gray-500 italic px-2">No iterations yet.</p>
                ) : (
                  messages.filter(m => m.imageUrl).reverse().map((msg, i) => {
                    const totalImages = messages.filter(m => m.imageUrl).length;
                    const versionNum = totalImages - i;
                    const isActive = selectedMessageId ? selectedMessageId === msg.id : (i === 0);
                    
                    return (
                      <div 
                        key={`${msg.id}-${i}`}
                        onClick={() => { setSelectedMessageId(msg.id); setCanvasViewMode('2d'); }}
                        className={`p-2.5 rounded-lg bg-white/5 border transition-all cursor-pointer group ${isActive ? 'border-cyan-400 bg-cyan-400/[0.03]' : 'border-white/5 hover:border-cyan-400/30'}`}
                      >
                        <div className="flex justify-between items-start mb-1.5">
                          <span className={`text-[10px] font-mono ${isActive ? 'text-cyan-400 font-bold' : 'text-cyan-400/70'}`}>v{versionNum}.0</span>
                          <span className="text-[9px] text-gray-500">{msg.timestamp ? new Date(msg.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Recent'}</span>
                        </div>
                        <p className="text-[11px] text-gray-300 line-clamp-2 leading-relaxed mb-2">
                          {messages.find((m, idx) => idx === messages.indexOf(msg) - 1)?.content || "Initial design"}
                        </p>
                        <div className="flex gap-2">
                          <button 
                            type="button"
                            onClick={(e) => { e.stopPropagation(); setSelectedMessageId(msg.id); setCanvasViewMode('2d'); }}
                            className={`text-[9px] px-2 py-1 rounded transition-colors ${isActive ? 'bg-cyan-400 text-black font-semibold' : 'bg-cyan-400/10 text-cyan-400 hover:bg-cyan-400/20'}`}
                          >
                            {isActive ? 'Selected' : 'Preview'}
                          </button>
                          <button 
                            type="button"
                            onClick={(e) => { e.stopPropagation(); setSelectedMessageId(msg.id); setCanvasViewMode('code'); }}
                            className="text-[9px] px-2 py-1 rounded bg-white/5 text-gray-400 hover:bg-white/10 transition-colors"
                          >
                            Message details
                          </button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>

        <div className="workspace-right-foot">
          <div className="check-row">Compliance is not established by a generated drawing.</div>
          <Link href="/workspace/compliance" className="text-xs underline">Open traceable project compliance assessments</Link>
        </div>
      </aside>

      {actionError&&<p role="alert" className="fixed top-20 left-1/2 -translate-x-1/2 z-50 max-w-md bg-zinc-900 text-red-300 rounded p-3 border border-red-500/30">{actionError} <button type="button" className="underline" onClick={()=>setActionError("")}>Dismiss</button></p>}
      {/* ============ PROMPT BAR ============ */}
      <form 
        className="workspace-prompt-bar" 
        id="promptBar" 
        role="form" 
        onSubmit={(e) => { e.preventDefault(); if(!isLoading&&!isLoadingMessages&&!transcribing&&!isRecording) {setVoiceDraft(false);handleSendMessage(selectedMsg?.imageUrl || undefined);} }}
      >
        <div className="flex items-center gap-2 mb-2 px-1">
          <span className="text-[10px] text-gray-500 uppercase tracking-wider font-semibold">Jurisdiction</span>
          <Select
            value={chatJurisdiction}
            onValueChange={(v) => setChatJurisdiction(v as 'standard' | 'US_IRC_BASELINE')}
          >
            <SelectTrigger className="w-[240px] h-7 text-[10px] bg-zinc-900/50 border-white/10 text-gray-300">
              <SelectValue placeholder="Select jurisdiction" />
            </SelectTrigger>
            <SelectContent className="bg-zinc-900 border-white/10 text-gray-100">
              <SelectItem value="standard" className="text-[10px]">Standard (no IRC screening)</SelectItem>
              <SelectItem value="US_IRC_BASELINE" className="text-[10px]">USA — IRC baseline screening</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <AecIntentPreview user={user} text={inputValue}/>
        <div className="workspace-prompt-shell">
          <textarea 
            ref={promptInputRef}
            className="workspace-prompt-input" 
            id="promptInput" 
            rows={1} 
            placeholder="Describe a design, or type /reference IFC walls to search references" 
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            disabled={transcribing||isLoadingMessages}
            aria-label={voiceDraft?"Review voice transcript; verify every dimension and unit before submitting":"Design prompt"}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if(!isLoading&&!isLoadingMessages&&!transcribing&&!isRecording) {setVoiceDraft(false);handleSendMessage(selectedMsg?.imageUrl || undefined);} } }}
          />

          <div className="workspace-prompt-actions">
            <button 
              type="button" 
              className={`workspace-mic-btn ${isRecording ? 'recording' : ''}`} 
              onClick={handleMicClick}
              disabled={transcribing||isLoadingMessages}
              aria-label={isRecording?'Stop voice recording':'Voice input'}
              title={transcribing?'Transcribing…':isRecording?'Stop voice recording':'Voice input (external transcription provider; maximum 55 seconds)'}
            >
              <Mic className="w-4 h-4" />
            </button>
            <button 
              type="submit" 
              className="workspace-send-btn" 
              title="Send"
              disabled={!inputValue.trim() || isLoading || isLoadingMessages || transcribing || isRecording}
            >
              <Send className="w-4 h-4" />
            </button>
          </div>
        </div>
      </form>
      


      <ShareModal 
        isOpen={isShareModalOpen} 
        onClose={() => setIsShareModalOpen(false)} 
        sessionTitle={currentSession?.title || "New Project"}
        previewImage={lastImage}
      />

      <CommentSidebar 
        isOpen={isCommentSidebarOpen}
        onClose={() => setIsCommentSidebarOpen(false)}
        currentUser={user?.firstname ? `${user.firstname} ${user.lastname || ''}`.trim() : (user?.email?.split('@')[0] || 'User')}
      />
    </div>
  );
}
