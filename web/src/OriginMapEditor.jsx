import React,{lazy,Suspense,useCallback,useEffect,useRef,useState} from 'react';
import {fetchJson} from './api.js';
import LocationMap from './LocationMap.jsx';
const OpenStreetPicker = lazy(() => import('./OpenStreetPicker.jsx'));

export function useOriginEditor(seed){
  const [query,setQuery]=useState(seed?.address||''),[places,setPlaces]=useState([]);
  const [point,setPoint]=useState(seed?.lat!=null?seed:null);
  const [message,setMessage]=useState(''),[pending,setPending]=useState(false),[key,setKey]=useState('');
  const active=useRef(null);
  useEffect(()=>()=>active.current?.abort(),[]);
  const choosePlace=useCallback(place=>{
    active.current?.abort();setPending(false);setMessage('');setPoint(place);
  },[]);
  const chooseLocation=useCallback(async(lat,lng)=>{
    active.current?.abort();
    const ctl=new AbortController();active.current=ctl;
    setPoint({lat,lng});setMessage('선택한 지점의 주소를 확인하는 중…');setPending(true);
    try{
      const found=await fetchJson('map/address',{lat,lng},ctl.signal);
      if(!ctl.signal.aborted){setPoint(found);setMessage('')}
    }catch(err){if(!ctl.signal.aborted)setMessage(err.message)}
    finally{if(!ctl.signal.aborted)setPending(false)}
  },[]);
  function edit(text){
    active.current?.abort();setPending(false);setMessage('');setPlaces([]);setPoint(null);setQuery(text);
  }
  async function search(e){
    e.preventDefault();
    if(!query.trim())return;
    active.current?.abort();
    const ctl=new AbortController();active.current=ctl;
    setPoint(null);setMessage('검색 중…');setPending(true);setPlaces([]);
    try{
      const result=await fetchJson('map/places',{query:query.trim()},ctl.signal);
      if(!ctl.signal.aborted){
        setKey(result.javascriptKey);setPlaces(result.places);
        setMessage(result.places.length?'':'검색 결과가 없습니다. 지도를 눌러 직접 선택할 수 있습니다.');
      }
    }catch(err){if(!ctl.signal.aborted)setMessage(err.message)}
    finally{if(!ctl.signal.aborted)setPending(false)}
  }
  function begin(next){
    edit(next?.address||'');
    if(next?.lat!=null)setPoint(next);
  }
  return {point,places,query,message,pending,key,setKey,edit,begin,search,choosePlace,chooseLocation};
}

export function OriginFields({editor,onConfirm,children,label="출발지",confirmLabel,saving,unchanged}){
  const {query,edit,search,places,point,choosePlace,message,pending,key}=editor;
  return <div className="origin-map-editor">
    <form className="inline job-search" onSubmit={search}>
      <label>{label} 주소 또는 장소명<input type="search" value={query} maxLength={100}
        placeholder="예: 서울시청 또는 세종대로 110" onChange={e=>edit(e.target.value)}/></label>
      <button disabled={!query.trim()}>카카오 주소 검색</button>
    </form>
    <small>지도에서 지점을 누르거나 주소를 검색해 선택하세요.</small>
    {children}
    {message&&<p role="status">{message}</p>}
    {point?.address&&!unchanged&&<div className="origin-confirm" aria-live="polite"><div><strong>{point.name||point.address}</strong>
      {point.name&&point.name!==point.address&&<p>{point.address}</p>}</div>
      <button type="button" className="primary" disabled={pending||saving} onClick={()=>onConfirm(point,key)}>{confirmLabel}</button></div>}
    {places.length>0&&<div className="map-choices">{places.map((p,i)=><button key={i} type="button"
      aria-pressed={p===point} onClick={()=>choosePlace(p)}>{p.name}{p.name!==p.address&&<small>{p.address}</small>}</button>)}</div>}
  </div>;
}

export default function OriginMapEditor({seed,onConfirm,label="출발지",confirmLabel="이 위치 선택",saving=false}){
  const editor=useOriginEditor(seed);
  const unchanged=!!seed && seed.address===editor.point?.address && seed.lat===editor.point?.lat && seed.lng===editor.point?.lng;
  return <OriginFields editor={editor} onConfirm={onConfirm} label={label} confirmLabel={confirmLabel} saving={saving} unchanged={unchanged}>
    <LocationMap origin={editor.point} candidates={editor.places} onCandidate={editor.choosePlace}
      onLocation={editor.chooseLocation} onKey={editor.setKey} label={label+" 선택 지도"}
      fallback={<Suspense fallback={<p role="status">지도를 여는 중…</p>}>
        <OpenStreetPicker point={editor.point} places={editor.places} onPlace={editor.choosePlace}
          onLocation={editor.chooseLocation} label={label+" 선택 지도"}/>
      </Suspense>}/>
  </OriginFields>;
}
