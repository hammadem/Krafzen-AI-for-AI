import {getApiBaseUrl} from "@/lib/api/utils";
export type Opening={kind:"door"|"window";side:"north"|"south"|"east"|"west";offset_m:number;clear_width_m:number};
export type RoomSpec={room_name:string;exterior_width_m:number;exterior_length_m:number;wall_thickness_m:number;openings:Opening[]};
export type TemplateBody={name:string;category:"residential"|"commercial"|"industrial"|"other";spec:RoomSpec};
export type RoomTemplate=TemplateBody & {id:string;updated_at:string};
export async function assetRequest(token:string,path:string,method="GET",body?:unknown){
 const raw=body instanceof Blob;
 const r=await fetch(getApiBaseUrl().replace(/\/$/,"")+"/api/v1/"+path,{method,cache:"no-store",signal:AbortSignal.timeout(120000),headers:{Authorization:"Bearer "+token,...(body!==undefined?{"Content-Type":raw?body.type:"application/json"}:{})},...(body!==undefined?{body:raw?body:JSON.stringify(body)}:{})});
 if(!r.ok){const data=await r.json().catch(()=>({}));throw Error(typeof data.detail==="string"?data.detail:"Personal asset request failed ("+r.status+")");}
 return r;
}
export async function readAvatar(token:string):Promise<string|undefined>{
 const r=await assetRequest(token,"users/avatar");if(r.status===204)return undefined;
 const blob=await r.blob();if(blob.type!=="image/png"||blob.size>300000)throw Error("Invalid saved avatar");
 return await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onerror=reject;reader.onload=()=>resolve(String(reader.result));reader.readAsDataURL(blob);});
}
