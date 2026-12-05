import React from 'react';
import {money} from './api.js';

const modes={WALK:'도보', BUS:'버스', SUBWAY:'지하철', TRAIN:'열차', EXPRESSBUS:'고속·시외버스', AIRPLANE:'항공', FERRY:'선박'};

function lineName(line){
  return line.replace(/^([^:]+):([0-9]+(?:-[0-9]+)?)$/, '$1 $2번').replace(/^수도권(?=\d)/,'수도권 ');
}

function legName(leg){
  const mode=modes[leg.mode] || '대중교통';
  return leg.lines.length ? mode+' '+lineName(leg.lines[0]) : mode;
}

function itinerary(route){
  const rides=route.legs.filter(leg=>leg.mode!=='WALK');
  const journey=rides.map(legName).join(' → ');
  return journey || (route.legs.length?'도보':'노선 정보 미제공');
}

function metrics(route){
  return ['편도 '+route.minutes+'분', Number.isFinite(route.oneWay)?money(route.oneWay):'전체 운임 미제공',
    route.transfers!=null && (route.transfers===0?'환승 없음':'환승 '+route.transfers+'회'),
    route.walkMinutes!=null && '도보 '+route.walkMinutes+'분'].filter(Boolean).join(' · ');
}

export function FareRoutePicker({routes, index, onSelect}){
  if(routes.length<2)return null;
  return <div className="fare-routes"><details><summary>경로 {routes.length}개 비교</summary>
      <div role="group" aria-label="경로 선택">{routes.map((option,i)=>
        <button type="button" key={i} aria-pressed={i===index} onClick={()=>onSelect(i)}>
          <strong>{option.labels.join(' · ')}</strong>
          <span>{itinerary(option)}</span><small>{metrics(option)}</small>
        </button>)}</div>
    </details></div>;
}

export default function FareRoutes({route}){
  const rides=route.legs.filter(leg=>leg.mode!=='WALK');
  return <section className="fare-routes" aria-label="대중교통 경로">
    <h3>{itinerary(route)}</h3>
    <p>{route.labels.join(' · ')} · {metrics(route)}</p>
    {rides.length>0&&<ol aria-label="승하차 안내">{rides.map((leg,i)=>
      <li key={i}><b>{legName(leg)}</b>
        <span>{leg.from?leg.from+' 승차':'승차 위치 미제공'} → {leg.to?leg.to+' 하차':'하차 위치 미제공'}</span>
        {leg.lines.length>1&&<small>같은 구간에서 이용 가능 · {leg.lines.slice(1).map(lineName).join(', ')}</small>}
      </li>)}</ol>}
  </section>;
}
