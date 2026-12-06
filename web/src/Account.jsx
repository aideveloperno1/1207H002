import React, {createContext, useCallback, useContext, useEffect, useRef, useState} from 'react';

const Account = createContext(null);
export const useAccount = () => useContext(Account);

export async function accountApi(path, method='GET', body, user, signal, key, binary=false) {
  const headers = {'X-Service03':'1'};
  if (key) headers['Idempotency-Key']=key;
  if (user) headers['X-Account'] = encodeURIComponent(user);
  const form=body instanceof FormData;
  if (body&&!form) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/'+path, {method, headers, credentials:'same-origin',
    cache:'no-store', signal, body:form?body:body && JSON.stringify(body)});
  if (binary && response.ok) return response.blob();
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.message || '요청을 완료하지 못했습니다.'), {code:result.error});
  return result;
}

export function AccountProvider({children}) {
  const [info,setInfo] = useState({user:null,origin:'',calendarConnected:false,calendarConfigured:false});
  const [error,setError] = useState('');
  const [ready,setReady] = useState(false);
  const latest = useRef(0);
  const accept = useCallback(value=>{
    latest.current++;
    setInfo(value);
    setReady(true);
    setError('');
  },[]);
  const refresh = useCallback(async ()=>{
    const id = ++latest.current;
    try {
      const result = await accountApi('account');
      if (id===latest.current) accept(result);
      return result;
    } catch {
      if (id===latest.current){setError('계정 상태를 확인하지 못했습니다.');setReady(true)}
      return null;
    }
  },[accept]);
  useEffect(()=>{
    refresh();
    window.addEventListener('focus',refresh);
    window.addEventListener('pageshow',refresh);
    return ()=>{
      latest.current++;
      window.removeEventListener('focus',refresh);
      window.removeEventListener('pageshow',refresh);
    };
  },[refresh]);
  return <Account.Provider value={{...info,ready,error,refresh,accept}}>{children}</Account.Provider>;
}

export function AccountMenu() {
  const account = useAccount();
  const [signup,setSignup] = useState(false);
  const [pending,setPending] = useState(false);
  const [error,setError] = useState('');
  const box = useRef(null);
  useEffect(()=>{
    const url = new URL(location.href);
    if (account.googleLinked && url.searchParams.get('google')==='linked') {
      box.current.open=true;
      url.searchParams.delete('google');
      history.replaceState(history.state,'',url);
    }
  },[account.googleLinked]);
  async function google() {
    if (pending) return;
    setPending(true);
    setError('');
    try {
      const {url} = await accountApi('account/google/start','POST',
        {intent:account.user?'link':'login',return_hash:location.hash||'#home'}, account.user);
      window.location.assign(url);
    } catch (err) {
      setError(err.message);
      setPending(false);
    }
  }
  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    setPending(true);
    setError('');
    try {
      const result = account.user
        ? await accountApi('account/logout','POST',null,account.user)
        : await accountApi(signup?'account/register':'account/login','POST',Object.fromEntries(data));
      box.current.open=false;
      account.accept(result);
    } catch (err) { setError(err.message); }
    finally { setPending(false); }
  }
  const label = account.user?.startsWith('google:') ? 'Google 회원' : account.user;
  return <details className="account-menu" ref={box}><summary>{label ? label+' · 내 계정' : '로그인'}</summary>
    <form onSubmit={submit}>
      {account.user && <a href="#profile" onClick={() => {box.current.open=false;}}>내 정보</a>}
      {account.googleLinked ? <p>Google 계정 연결됨</p> :
        <button type="button" className="secondary" disabled={pending} onClick={google}>
          {account.user?'Google 계정 연결':'Google로 계속하기'}
        </button>}
      {!account.user && <>
        <small className="account-hint">기존 회원은 아이디로 로그인한 뒤 내 계정에서 Google을 연결하세요.</small>
        <strong>{signup?'아이디로 회원가입':'아이디로 로그인'}</strong>
        <label>아이디<input name="name" required minLength={3} maxLength={40} pattern="[a-zA-Z0-9가-힣_\-]+" title="한글·영문·숫자·밑줄·하이픈 3~40자" autoComplete="username"/></label>
        <label>비밀번호<input name="password" type="password" required minLength={8} maxLength={128} placeholder="8자 이상" autoComplete={signup?'new-password':'current-password'}/></label>
      </>}
      <button className="primary" disabled={pending}>{account.user?'로그아웃':signup?'가입하고 로그인':'로그인하기'}</button>
      {!account.user && <button type="button" className="text-button" onClick={()=>{setSignup(!signup);setError('');}}>{signup?'기존 계정으로 로그인':'회원가입'}</button>}
      {(error || account.error) && <p role="alert">{error || account.error}</p>}
    </form>
  </details>;
}
