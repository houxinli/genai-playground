export const PAPERBRIDGE_TOKEN_KEY="paperbridge_session_token";
export const PAPERBRIDGE_SIGNED_OUT_KEY="paperbridge_novels_signed_out";
export function hostedToken(storage=globalThis.localStorage) {
 try{return storage?.getItem(PAPERBRIDGE_TOKEN_KEY)||null;}catch{return null;}
}
export function hostedSignedOut(storage=globalThis.localStorage) {
 try{return storage?.getItem(PAPERBRIDGE_SIGNED_OUT_KEY)==="1";}catch{return false;}
}
export function clearHostedToken(signedOut=false,storage=globalThis.localStorage) {
 try{storage?.removeItem(PAPERBRIDGE_TOKEN_KEY);if(signedOut)storage?.setItem(PAPERBRIDGE_SIGNED_OUT_KEY,"1");}catch{}
}
export function loginTarget(hash="") {
 const safe=/^#\/(?:offline|(?:read|library|offline)\/[0-9a-f]{64})$/.test(hash)?hash:"";
 return "/novels/?next="+encodeURIComponent("/translation/"+safe);
}
export async function loadIntegration(fetcher=globalThis.fetch) {
 const r=await fetcher("./integration.json",{cache:"no-store",credentials:"same-origin"});
 if(!r.ok)throw new Error("暂时无法读取工作台登录配置。");
 const v=await r.json();if(!["token","paperbridge"].includes(v.auth_mode))throw new Error("工作台登录配置无效。");
 return v.auth_mode;
}
export async function logoutHosted(fetcher=globalThis.fetch) {
 const token=hostedToken();
 const r=await fetcher("/api/auth/logout",{method:"POST",credentials:"same-origin",headers:token?{Authorization:"Bearer "+token}:{}});
 if(!r.ok&&r.status!==401)throw new Error("退出未完成，请重试。");
 clearHostedToken(true);
}
