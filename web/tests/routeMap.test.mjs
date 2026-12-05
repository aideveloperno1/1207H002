import test from 'node:test';
import assert from 'node:assert/strict';
import {routeStops} from '../src/routeMap.js';

test('같은 역 환승은 한 곳에, 걸어서 환승하면 두 정류장에 표시',()=>{
  const first={mode:'BUS',from:'A',to:'B',startPoint:[37,127],endPoint:[37.1,127.1]};
  const next={mode:'SUBWAY',from:'B',to:'C',startPoint:[37.1001,127.1],endPoint:[37.2,127.2]};
  const labels=legs=>routeStops(legs).map(s=>[s.role,s.name]);
  assert.deepEqual(labels([first,next]),[['승차','A'],['환승 1','B'],['하차','C']]);
  assert.deepEqual(labels([first,{mode:'WALK'},{...next,from:'B역'}]),
    [['승차','A'],['환승 1 하차','B'],['환승 1 승차','B역'],['하차','C']]);
  assert.deepEqual(labels([{mode:'WALK'}]),[]);
  assert.deepEqual(labels([{...first,startPoint:null}]),[['하차','B']]);
});
