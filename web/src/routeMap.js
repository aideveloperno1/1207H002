export function routeStops(legs){
  const rides=legs.filter(leg=>leg.mode!=='WALK');
  if(!rides.length)return [];
  const stops=[];
  function add(role, name, point){
    if(point)stops.push({role, name:name||'', point});
  }
  add('승차', rides[0].from, rides[0].startPoint);
  for(let i=1;i<rides.length;i++){
    const previous=rides[i-1], next=rides[i];
    const end=previous.endPoint, start=next.startPoint, role='환승 '+i;
    // Two platforms at the same station share a marker. Walking transfers keep both stops.
    const stationRadius=previous.mode==='SUBWAY' && next.mode==='SUBWAY'?0.005:0.001;
    const sameStation=end && start && previous.to && previous.to===next.from &&
      Math.abs(end[0]-start[0])<stationRadius && Math.abs(end[1]-start[1])<stationRadius;
    if(sameStation)add(role,next.from,start);
    else{
      add(role+' 하차',previous.to,end);
      add(role+' 승차',next.from,start);
    }
  }
  const last=rides[rides.length-1];
  add('하차',last.to,last.endPoint);
  return stops;
}
