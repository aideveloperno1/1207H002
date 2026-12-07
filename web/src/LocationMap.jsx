import React,{useEffect,useMemo,useRef,useState} from 'react';
import {fetchJson} from './api.js';
import {routeStops} from './routeMap.js';

let sdkPromise;
export function loadMaps(key){
  if(window.kakao?.maps?.Map)return Promise.resolve(window.kakao.maps);
  if(sdkPromise)return sdkPromise;
  sdkPromise=new Promise((resolve,reject)=>{
    const script=document.createElement('script');
    const timer=setTimeout(fail,12000);
    function fail(){
      clearTimeout(timer);
      script.remove();
      reject(new Error('지도 표시 실패'));
    }
    script.async=true;
    script.src='https://dapi.kakao.com/v2/maps/sdk.js?'+new URLSearchParams({appkey:key,autoload:'false'});
    script.onerror=fail;
    script.onload=()=>{
      if(!window.kakao?.maps?.load){fail();return}
      window.kakao.maps.load(()=>{clearTimeout(timer);resolve(window.kakao.maps)});
    };
    document.head.append(script);
  }).catch(error=>{sdkPromise=undefined;throw error});
  return sdkPromise;
}

const none = [];

export default function LocationMap({destination, origin, route, apiKey, candidates=none, restaurants=none,
  lodgings=none,facilities=none,selectedLodging='',onLodging,
  onLocation, onCandidate, onRestaurant, selected='', onKey, label='방문지 지도', fallback}){
  const container = useRef(null), buttons = useRef(new Map());
  const [view,setView] = useState(null), [failed,setFailed] = useState(false);
  const stops=useMemo(()=>routeStops(route?.legs || none),[route]);
  const fitRoute=useRef(null);
  function showStop(stop){
    if(!view)return;
    view.map.setLevel(3);
    view.map.setCenter(new view.maps.LatLng(...stop.point));
  }
  useEffect(()=>{
    const node=container.current, ctl=new AbortController();
    let observer;
    async function mount(){
      const key=apiKey || (await fetchJson('map/config',undefined,ctl.signal)).javascriptKey;
      if(!key)throw new Error();
      const maps=await loadMaps(key);
      if(ctl.signal.aborted)return;
      const map=new maps.Map(node,{center:new maps.LatLng(37.5665,126.9780),level:5});
      map.addControl(new maps.ZoomControl(),maps.ControlPosition.RIGHT);
      observer=new ResizeObserver(()=>map.relayout());
      observer.observe(node);
      onKey?.(key);
      setView({map,maps});
    }
    setFailed(false);
    mount().catch(()=>{if(!ctl.signal.aborted)setFailed(true)});
    return ()=>{ctl.abort();observer?.disconnect();node.replaceChildren()};
  },[apiKey,onKey]);

  useEffect(()=>{
    if(!view||!onLocation)return;
    const click=e=>onLocation(e.latLng.getLat(),e.latLng.getLng());
    view.maps.event.addListener(view.map,'click',click);
    return ()=>view.maps.event.removeListener(view.map,'click',click);
  },[view,onLocation]);

  useEffect(()=>{
    if(!view)return;
    const {map,maps}=view, layers=[], positions=[], disposers=[];
    function position(point){
      const pos=new maps.LatLng(point.lat,point.lng);
      positions.push(pos);
      return pos;
    }
    function pin(point,title){
      const pos=position(point);
      layers.push(new maps.Marker({map,position:pos,title:point.name||title}));
      const tag=document.createElement('span');
      tag.className=title==='출발지'?'origin-map-label':'visit-map-label';
      tag.textContent=title;
      layers.push(new maps.CustomOverlay({map,position:pos,content:tag,yAnchor:2.4,zIndex:4}));
    }
    const first=route?.legs[0]?.startPoint, last=route?.legs.at(-1)?.endPoint;
    if(destination)pin(destination,'목적지');
    else if(last)pin({lat:last[0],lng:last[1]},'목적지');
    if(origin)pin(origin,'출발지');
    else if(first)pin({lat:first[0],lng:first[1]},'출발지');
    for(const facility of facilities)pin(facility,facility.name);
    for(const leg of route?.legs || none){
      const walking=leg.mode==='WALK';
      for(const path of leg.paths || none){
        const coords=path.map(([lat,lng])=>position({lat,lng}));
        layers.push(new maps.Polyline({map,path:coords,strokeWeight:walking?4:5,
          strokeColor:walking?'#494f5c':'#185cad',strokeOpacity:0.9,strokeStyle:walking?'shortdash':'solid'}));
      }
    }
    for(const stop of stops){
      const tag=document.createElement('span');
      tag.className='route-stop';
      tag.dataset.kind=stop.role.split(' ')[0];
      tag.textContent=stop.role;
      tag.title=[stop.role,stop.name].join(' · ');
      if(stop.name){
        const name=document.createElement('b');
        name.textContent=stop.name;
        tag.append(name);
      }
      const [lat,lng]=stop.point;
      layers.push(new maps.CustomOverlay({map,position:position({lat,lng}),content:tag,zIndex:6,
        yAnchor:stop.role.endsWith(' 승차')?0:1}));
    }
    for(const candidate of candidates){
      const marker=new maps.Marker({map,position:position(candidate),title:candidate.name,clickable:true});
      const click=()=>onCandidate(candidate);
      maps.event.addListener(marker,'click',click);
      disposers.push(()=>maps.event.removeListener(marker,'click',click));
      layers.push(marker);
    }
    restaurants.forEach((r,i)=>{
      const button=document.createElement('button');
      button.type='button';button.className='meal-pin';button.dataset.best=String(i===0);
      button.textContent=i===0?'1 · '+r.cheapest.price.toLocaleString()+'원':String(i+1);
      button.setAttribute('aria-label',r.name+' '+r.cheapest.name+' '+r.cheapest.price+'원');
      button.onclick=()=>onRestaurant(r.id);
      buttons.current.set(r.id,button);
      layers.push(new maps.CustomOverlay({map,position:position(r),content:button,yAnchor:1,zIndex:i===0?3:2,clickable:true}));
    });
    lodgings.forEach((place,i)=>{
      const button=document.createElement('button');
      button.type='button';button.className='lodging-pin';
      button.textContent=(i+1)+' · '+place.stayType;
      button.setAttribute('aria-label',[place.name,place.stayType,'직선 '+place.distance+'m'].join(' · '));
      button.onclick=()=>onLodging(place.id);
      buttons.current.set(place.id,button);
      layers.push(new maps.CustomOverlay({map,position:position(place),content:button,yAnchor:1,zIndex:3,clickable:true}));
    });
    // While picking an origin, keep distant search hits legible.
    let focus=positions;
    if(onLocation && (origin || candidates.length)){
      focus=(origin?[origin]:candidates).map(p=>new maps.LatLng(p.lat,p.lng));
    }
    function fit(){
      if(focus.length===1){map.setLevel(4);map.setCenter(focus[0])}
      else if(focus.length){
        const bounds=new maps.LatLngBounds();
        focus.forEach(pos=>bounds.extend(pos));map.setBounds(bounds,55,45,40,45);
      }
    }
    fit();
    fitRoute.current=fit;
    return ()=>{fitRoute.current=null;disposers.forEach(remove=>remove());layers.forEach(layer=>layer.setMap(null));buttons.current.clear()};
  },[view,destination,origin,route,stops,candidates,restaurants,lodgings,facilities,onLodging,onCandidate,onLocation,onRestaurant]);
  useEffect(()=>{
    for(const [id,button] of buttons.current)button.setAttribute('aria-pressed',String(id===(selectedLodging||selected)));
    const place=lodgings.find(item=>item.id===selectedLodging);
    if(view&&place){
      view.map.setLevel(3);
      view.map.setCenter(new view.maps.LatLng(place.lat,place.lng));
    }else if(lodgings.length)fitRoute.current?.();
  },[view,selected,selectedLodging,lodgings,onLodging,restaurants,destination,origin,candidates,onCandidate,onLocation,onRestaurant]);
  if (failed && fallback) return fallback;
  return <>{failed&&<p role="status">지도를 불러오지 못했습니다. 주소와 목록에서 위치를 확인하세요.</p>}
    <div hidden={failed} ref={container} className="kakao-canvas" role="region" aria-label={label}/>
    {route&&!failed&&<div className="route-map-key">
      <div><b>{route.labels.join(' · ')}</b>
        {route.legs.some(leg=>leg.mode!=='WALK'&&leg.paths?.length)&&<span className="ride-key">대중교통</span>}
        {route.legs.some(leg=>leg.mode==='WALK'&&leg.paths?.length)&&<span className="walk-key">도보</span>}
      </div>
      {!!stops.length&&<div role="group" aria-label="지도에서 승하차 지점 보기">
        {stops.map((stop,i)=><button type="button" key={i} onClick={()=>showStop(stop)}>{stop.role} · {stop.name||'위치 보기'}</button>)}
        <button type="button" onClick={()=>fitRoute.current?.()}>전체 경로 보기</button>
      </div>}
      {(!route.legs.length||route.legs.some(leg=>!leg.paths?.length))&&<small>경로선이 제공된 구간만 지도에 표시합니다.</small>}
    </div>}</>;
}
