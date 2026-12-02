import { getApiBaseUrl } from "./utils";

export interface ComplianceViolation {
    rule_id: string;
    message: string;
    suggestion: string;
}

/** USA IRC baseline screening payload from POST /chat/generate when jurisdiction is US_IRC_BASELINE */
export interface CompliancePayload {
    jurisdiction_id: string;
    jurisdiction_label: string;
    score_percent: number | null;
    status_label: string;
    passed_rules: number;
    applicable_rules: number;
    violations: ComplianceViolation[];
    suggestions: string[];
    disclaimer: string;
    layout_extract?: Record<string, unknown>;
}

export interface ChatResponse {
    session_id: string;
    message_id?: string; // ID of created assistant message (for feedback)
    original_prompt: string;
    ollama_response: string;
    validated_response: string;
    image_url: string;
    remaining_minutes?: number;
    compliance?: CompliancePayload | null;
}

export type ChatJurisdiction = "standard" | "US_IRC_BASELINE";

export async function sendChatMessage(
    message: string,
    history: { role: string, content: string, imageUrl?: string }[] = [],
    token?: string,
    sessionId?: string,
    jurisdiction?: ChatJurisdiction,
    previousImageUrl?: string
): Promise<ChatResponse> {
    const headers: Record<string, string> = {
        'Content-Type': 'application/json',
    };
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }

    const reference = /^\/reference(?:\s|$)/i.test(message.trim());
    const naturalSource=/^how many (?:walls|slabs|doors|windows|rooms|spaces|columns|beams|stairs|roofs|elements|mep elements|pipes|ducts|cable carriers|terminals|fittings)\b/i.test(message.trim())
        || /^(?:list|show) (?:all |the )?(?:walls|slabs|doors|windows|rooms|spaces|columns|beams|stairs|roofs|elements|mep elements|pipes|ducts|cable carriers|terminals|fittings) (?:(?:in|from) (?:this model|the model|the IFC model|")|(?:on|in) (?:storey|floor) ")/i.test(message.trim())
        || /^(?:list|show) (?:all |the )?(?:storeys|floors)(?:$|[.?!]| (?:in|from) (?:this model|the model|the IFC model|"))/i.test(message.trim())
        || /^(?:which|list) (?:walls|slabs|doors|windows|rooms|spaces|columns|beams|stairs|roofs|elements|mep elements|pipes|ducts|cable carriers|terminals|fittings) (?:are missing|missing) property "/i.test(message.trim())
        || /^(?:inspect|show dimensions (?:in|of)|extract dimensions (?:from|of)) (?:this drawing|the drawing|")/i.test(message.trim())
        || /^(?:what is|show|calculate) (?:the )?total (?:net|gross) (?:slab|space|floor) area\b/i.test(message.trim())
        || /^(?:what are (?:the )?dimensions of|show dimensions of|measure) (?:room|space) "/i.test(message.trim());
    const projectFile=/^\/(?:drawing|model|ifc|calc)(?:\s|$)/i.test(message.trim())||naturalSource;
    if ((reference||projectFile) && !sessionId) throw new Error("Open a saved design session first.");
    const body: Record<string, unknown> = projectFile?{session_id:sessionId,question:message.trim(),...(previousImageUrl?{previous_image_url:previousImageUrl}:{})}:reference
        ? {session_id:sessionId, question:message.trim().replace(/^\/reference\s*/i,"")}
        : { message, history };
    if (!reference&&!projectFile) {
        if (sessionId) body.session_id = sessionId;
        if (jurisdiction === "US_IRC_BASELINE") body.jurisdiction = "US_IRC_BASELINE";
        if (previousImageUrl) body.previous_image_url = previousImageUrl;
    }

    const response = await fetch(`${getApiBaseUrl()}/api/v1/chat/${projectFile?"project-file-query":reference?"reference":"generate"}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
    });

    if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const detail = errorData?.detail;
        const message = typeof detail === 'string'
            ? detail
            : Array.isArray(detail) && detail[0]?.msg
                ? detail[0].msg
                : response.status === 402
                    ? 'No chat requests remaining. Subscribe to a plan to continue, or wait for your billing cycle to renew.'
                    : 'Failed to generate response';
        throw new Error(message);
    }

    return response.json();
}

export async function createChatSession(title: string = "New Chat", token: string, projectId?: string) {
    const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`
    };
    const res = await fetch(`${getApiBaseUrl()}/api/v1/chat/session`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ title, ...(projectId ? {project_id: projectId} : {}) })
    });
    if (!res.ok) throw new Error("Could not open design session (" + res.status + ").");
    return res.json();
}

export async function fetchChatHistory(token: string): Promise<Array<{ id: string; title?: string; created_at: string; updated_at: string }>> {
    const headers = { 'Authorization': `Bearer ${token}` };
    const url = `${getApiBaseUrl()}/api/v1/chat/history`;
    const res = await fetch(url, { headers });
    if (!res.ok) {
        let detail = `Failed to fetch history (${res.status})`;
        try {
            const body = await res.json();
            if (body?.detail) {
                const d = body.detail;
                detail += typeof d === 'string' ? `: ${d}` : `: ${d?.error ?? JSON.stringify(d)}`;
            }
        } catch {
            try {
                detail += `: ${await res.text()}`;
            } catch {
                // ignore
            }
        }
        throw new Error(detail);
    }
    const data = await res.json();
    if (!Array.isArray(data)) throw new Error("Invalid chat history response");
    return data;
}

export interface SessionMessageFromApi {
    id: string;
    role: string;
    content?: string;
    image_url?: string;
    created_at: string;
    feedback?: { reaction: 'up' | 'down'; reason?: string };
    compliance?: CompliancePayload | null;
}

export interface PaginatedSessionMessages {
    messages: SessionMessageFromApi[];
    has_more: boolean;
    next_cursor?: string | null;
}

export async function fetchSessionMessages(
    sessionId: string,
    token: string,
    limit: number = 30,
    before?: string
): Promise<PaginatedSessionMessages> {
    const headers = { 'Authorization': `Bearer ${token}` };
    let url = `${getApiBaseUrl()}/api/v1/chat/history/${sessionId}?limit=${limit}`;
    if (before) {
        url += `&before=${encodeURIComponent(before)}`;
    }
    const res = await fetch(url, { headers });
    if (!res.ok) throw new Error("Failed to fetch messages");
    const data = await res.json();
    if (Array.isArray(data)) {
        return { messages: data, has_more: false, next_cursor: null };
    }
    return data;
}

export async function submitMessageFeedback(
    messageId: string,
    reaction: 'up' | 'down',
    reason: string | undefined,
    token: string
): Promise<void> {
    const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`,
    };
    const res = await fetch(`${getApiBaseUrl()}/api/v1/chat/message/${messageId}/feedback`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ reaction, reason: reason || null }),
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || 'Failed to submit feedback');
    }
}

export async function updateChatSessionTitle(sessionId: string, title: string, token: string) {
    const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`
    };
    const res = await fetch(`${getApiBaseUrl()}/api/v1/chat/history/${sessionId}/title`, {
        method: 'PATCH',
        headers,
        body: JSON.stringify({ title })
    });
    if (!res.ok) throw new Error("Failed to update session title");
    return res.json();
}

export async function deleteChatSession(sessionId: string, token: string) {
    const headers = { 'Authorization': `Bearer ${token}` };
    const res = await fetch(`${getApiBaseUrl()}/api/v1/chat/history/${sessionId}`, {
        method: 'DELETE',
        headers
    });
    if (!res.ok) throw new Error("Failed to delete session");
    return res.json();
}

export const downloadDxf = async (imageUrl: string, prompt?: string, token?: string, messageId?:string) => {
    try {
        const headers: Record<string, string> = {
            'Content-Type': 'application/json',
        };
        if (token) {
            headers['Authorization'] = `Bearer ${token}`;
        }

        const response = await fetch(`${getApiBaseUrl()}/api/v1/chat/dxf`, {
            method: 'POST',
            headers,
            body: JSON.stringify({ image_url: imageUrl, prompt, ...(messageId?{message_id:messageId}:{}) }),
        });

        if (!response.ok) {
            let errorMessage = response.statusText;
            try {
                // Only try to parse JSON for error responses
                const errorData = await response.json();
                if (errorData.detail) {
                    errorMessage = errorData.detail;
                }
            } catch (e) {
                // Ignore json parse error, use statusText
            }
            throw new Error(`Failed to download DXF: ${errorMessage}`);
        }

        // For successful responses, return the binary blob directly
        return await response.blob();
    } catch (error) {
        console.error('Error downloading DXF:', error);
        throw error;
    }
};

/** DWG via ODA+Xvfb can take 1–3 minutes on cold start; avoid short client/proxy timeouts. */
const DESIGN_FILE_FETCH_MS = 5 * 60 * 1000;

export const downloadDesignFile = async (
    imageUrl: string,
    fileType: 'dxf' | 'dwg',
    prompt?: string,
    token?: string,
    signal?: AbortSignal,
    messageId?:string
) => {
    const headers: Record<string, string> = {
        'Content-Type': 'application/json',
    };
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }

    const timeoutController = new AbortController();
    const timeoutId = setTimeout(() => timeoutController.abort(), DESIGN_FILE_FETCH_MS);
    const onExternalAbort = () => timeoutController.abort();
    signal?.addEventListener('abort', onExternalAbort);

    let response: Response;
    try {
        response = await fetch(`${getApiBaseUrl()}/api/v1/chat/design-file`, {
            method: 'POST',
            headers,
            body: JSON.stringify({ image_url: imageUrl, prompt, file_type: fileType, ...(messageId?{message_id:messageId}:{}) }),
            signal: timeoutController.signal,
        });
    } catch (err) {
        if (err instanceof Error && err.name === 'AbortError') {
            if (signal?.aborted) {
                throw new Error('Download cancelled.');
            }
            throw new Error(
                `Generating ${fileType.toUpperCase()} took too long. Please wait a minute and try once — do not click repeatedly.`
            );
        }
        if (err instanceof TypeError) {
            throw new Error(
                `Could not reach the server while generating ${fileType.toUpperCase()}. ` +
                    'Wait for the current attempt to finish (can take 1–2 minutes) and try once.'
            );
        }
        throw err;
    } finally {
        clearTimeout(timeoutId);
        signal?.removeEventListener('abort', onExternalAbort);
    }

    if (!response.ok) {
        const text = await response.text();
        let errorMessage = (response.statusText || "").trim() || `HTTP ${response.status}`;
        try {
            const errorData = JSON.parse(text) as {
                detail?: string | Array<{ msg?: string }> | { msg?: string };
                message?: string;
            };
            const d = errorData?.detail;
            const m = errorData?.message;
            if (typeof d === "string" && d.trim()) {
                errorMessage = d.trim();
            } else if (typeof m === "string" && m.trim()) {
                errorMessage = m.trim();
            } else if (Array.isArray(d) && d.length > 0) {
                errorMessage = d
                    .map((x) => (typeof x?.msg === "string" ? x.msg : JSON.stringify(x)))
                    .join("; ");
            } else if (d && typeof d === "object" && "msg" in d && typeof (d as { msg?: string }).msg === "string") {
                errorMessage = (d as { msg: string }).msg;
            }
        } catch {
            if (text.trim()) {
                errorMessage = text.trim().slice(0, 800);
            }
        }
        throw new Error(`Failed to download ${fileType.toUpperCase()}: ${errorMessage}`);
    }

    return await response.blob();
};

async function recordingToWav(blob: Blob): Promise<Blob> {
    if (!blob.size || blob.size > 8 * 1024 * 1024) throw Error("Recording must be nonempty and at most 8 MB.");
    const context = new AudioContext();
    let decoded: AudioBuffer;
    try { decoded = await context.decodeAudioData(await blob.arrayBuffer()); }
    finally { await context.close(); }
    if (!Number.isFinite(decoded.duration) || decoded.duration <= 0 || decoded.duration > 60) throw Error("Recording must be at most 60 seconds.");
    const rate = 16000, frames = Math.max(1, Math.ceil(decoded.duration * rate));
    const offline = new OfflineAudioContext(1, frames, rate);
    const source = offline.createBufferSource();
    source.buffer = decoded; source.connect(offline.destination); source.start();
    const pcm = (await offline.startRendering()).getChannelData(0);
    const buffer = new ArrayBuffer(44 + pcm.length * 2), view = new DataView(buffer);
    const label = (at: number, value: string) => { for (let i=0; i<value.length; i++) view.setUint8(at+i,value.charCodeAt(i)); };
    label(0,"RIFF"); view.setUint32(4,buffer.byteLength-8,true); label(8,"WAVE"); label(12,"fmt ");
    view.setUint32(16,16,true); view.setUint16(20,1,true); view.setUint16(22,1,true); view.setUint32(24,rate,true);
    view.setUint32(28,rate*2,true); view.setUint16(32,2,true); view.setUint16(34,16,true); label(36,"data"); view.setUint32(40,pcm.length*2,true);
    for(let i=0;i<pcm.length;i++){const n=Math.max(-1,Math.min(1,pcm[i]));view.setInt16(44+i*2,n<0?n*32768:n*32767,true);}
    return new Blob([buffer],{type:"audio/wav"});
}

export async function transcribeAudio(audioBlob: Blob, token?: string, sessionId?: string | null): Promise<string> {
    const formData = new FormData();
    formData.append("file", await recordingToWav(audioBlob), "recording.wav");
    const headers: Record<string,string> = {};
    if(token) headers.Authorization = "Bearer " + token;
    const suffix=sessionId?"?session_id="+encodeURIComponent(sessionId):"";
    const response = await fetch(getApiBaseUrl()+"/api/v1/transcribe"+suffix,{method:"POST",headers,body:formData,signal:AbortSignal.timeout(100000)});
    if(!response.ok){
        const data=await response.json().catch(()=>({}));
        throw Error(typeof data.detail==="string"?data.detail:"Transcription failed.");
    }
    const data=await response.json();
    if(typeof data.text!=="string" || !data.text.trim())throw Error("Transcription returned no text.");
    return data.text;
}


export type ChatCadShape=({kind:"poly";points:[number,number][];closed:boolean}|{kind:"circle";center:[number,number];radius:number}|{kind:"text";point:[number,number];height:number;rotation:number;text:string}) & {handle?:string};
export interface ChatDrawingEvidence {
    message_id: string;
    mode: "synthetic_qa" | "raster_unverified" | "native_measured";
    layers: {name:string; entity_count:number; shapes?:ChatCadShape[]}[];
    bounds?:[number,number,number,number];
    file_id?:string;
    source_sha256?:string;
    insunits?:number;
    geometry?:{exterior_width_m?:number;exterior_length_m?:number;wall_thickness_m?:number;interior_clear_area_m2:number;openings?:{kind:string;side:string;offset_m:number;clear_width_m:number}[];room_count?:number;rooms?:{room_name:string;x_m:number;y_m:number;exterior_width_m:number;exterior_length_m:number;interior_clear_area_m2:number}[]};
    engineering_accuracy_verified: false;
    limitations: string;
}

export async function fetchChatDrawingEvidence(messageId:string,token:string,signal?:AbortSignal):Promise<ChatDrawingEvidence>{
    const response=await fetch(`${getApiBaseUrl()}/api/v1/chat/message/${encodeURIComponent(messageId)}/drawing-evidence`,{
        headers:{Authorization:`Bearer ${token}`},cache:"no-store",signal
    });
    if(!response.ok)throw Error("Saved drawing evidence unavailable ("+response.status+").");
    const data=await response.json() as ChatDrawingEvidence;
    if(data.message_id!==messageId||!Array.isArray(data.layers)||data.engineering_accuracy_verified!==false)throw Error("Invalid drawing evidence.");
    return data;
}
