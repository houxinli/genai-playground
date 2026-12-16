export const PAPERBRIDGE_TOKEN_KEY="paperbridge_session_token";
export const PAPERBRIDGE_SIGNED_OUT_KEY="paperbridge_novels_signed_out";
export const DEVICE_SCOPE_KEY="translation-studio.cookie-scope.v1";

export function deviceCredential(storage) {
  const bearer=hostedToken(storage);
  if (bearer) return bearer;
  try {
    const binding=(storage ?? globalThis.localStorage)?.getItem(DEVICE_SCOPE_KEY);
    return /^[0-9a-f]{64}$/.test(binding) ? "cookie:"+binding : null;
  } catch { return null; }
}

export function bindDevice(binding,storage) {
  if (!/^[0-9a-f]{64}$/.test(binding)) throw new Error("未能验证本机离线会话，请联网后重新连接。");
  const local=storage ?? globalThis.localStorage;
  local.setItem(DEVICE_SCOPE_KEY,binding);
  if (local.getItem(DEVICE_SCOPE_KEY)!==binding) throw new Error("无法保存本机离线会话，请允许站点存储。");
}

export function forgetDevice(storage) {
  try { (storage ?? globalThis.localStorage)?.removeItem(DEVICE_SCOPE_KEY); } catch {}
}

export function hostedToken(storage) {
 try{return (storage ?? globalThis.localStorage)?.getItem(PAPERBRIDGE_TOKEN_KEY)||null;}catch{return null;}
}
export function hostedSignedOut(storage) {
 try{return (storage ?? globalThis.localStorage)?.getItem(PAPERBRIDGE_SIGNED_OUT_KEY)==="1";}catch{return false;}
}
export function clearHostedToken(signedOut=false,storage) {
 forgetDevice(storage);
 try{storage ??= globalThis.localStorage;storage?.removeItem(PAPERBRIDGE_TOKEN_KEY);if(signedOut)storage?.setItem(PAPERBRIDGE_SIGNED_OUT_KEY,"1");}catch{}
}
export function loginTarget(hash="") {
 const safe=/^#\/(?:books|offline|study(?:\/(?:words|patterns))?|(?:read|library|offline)\/[0-9a-f]{64})$/.test(hash)?hash:"";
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
