export async function fetchJson(path,body,signal){
  const res=await fetch('/api/'+path,{method:body?'POST':'GET',signal,
    headers:body?{'Content-Type':'application/json','X-Service03':'1'}:{},cache:'no-store',
    body:body?JSON.stringify(body):undefined});
  const data=await res.json();
  if(!res.ok)throw Object.assign(new Error(data.message||'요청을 다시 시도해 주세요.'),data);
  return data;
}
export function money(n){return Number.isFinite(n)?n.toLocaleString('ko-KR')+'원':'운임 미확인'}
