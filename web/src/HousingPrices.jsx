import React from 'react';


const homes = {officetel:'오피스텔', villa:'연립·다세대', house:'단독·다가구', apartment:'아파트'};
const format = n => Number(n).toLocaleString('ko-KR');
const month = value => value.slice(0,4)+'.'+value.slice(4);

function bandLabel(index, limits, unit) {
  if (index===0) return format(limits[0])+unit+' 미만';
  if (index===limits.length) return format(limits[index-1])+unit+' 이상';
  return format(limits[index-1])+'~'+format(limits[index])+unit+' 미만';
}

// The API sends prices and deposit thresholds in units of 10,000 won.
function priceParts(value) {
  const eok = Math.floor(value / 10_000);
  const man = value % 10_000;
  if (!eok) return format(man) + '만';
  return format(eok) + '억' + (man ? ' ' + format(man) + '만' : '');
}

function priceRange(low, high) {
  const end = priceParts(high) + ' 원';
  if (low === high) return end;
  const start = high < 10_000 ? format(low) : priceParts(low);
  return start + '~' + end;
}

function depositRange(index, limits) {
  if (index === 0) return priceParts(limits[0]) + ' 원 미만';
  if (index === limits.length) return priceParts(limits[index - 1]) + ' 원 이상';
  return priceRange(limits[index - 1], limits[index]) + ' 미만';
}

function PriceBand({row,limits}) {
  const monthly = row.deposit !== null;
  return <div className="housing-band">
    <div className="housing-price">
      {monthly&&<span className="housing-price-label">월 임대료</span>}
      <strong>{priceRange(Number(row.low),Number(row.high))}</strong>
    </div>
    {monthly&&<div className="housing-price housing-deposit">
      <span className="housing-price-label">보증금</span>
      <span>{depositRange(row.deposit,limits)}</span>
    </div>}
    <small>{row.count}건{row.count>1&&' · 중앙값 '+priceParts(Number(row.middle))+' 원'}</small>
  </div>;
}

function Cell({groups,limits}) {
  if (!groups.length) return <td className="housing-empty">거래 없음</td>;
  const [main,...others]=groups.sort((a,b)=>b.count-a.count||a.deposit-b.deposit);
  return <td><PriceBand row={main} limits={limits}/>
    {others.length>0&&<details><summary>다른 보증금 {others.length}구간</summary>
      {others.map(row=><PriceBand key={row.deposit} row={row} limits={limits}/>)}
    </details>}
  </td>;
}

export function HousingTable({data,deal}) {
  const limits=data?.areaLimits||[30,60,85];
  const columns=Array.from({length:limits.length+1},(_,i)=>bandLabel(i,limits,'㎡'));
  return <>
    {data&&<p><strong>{data.region}</strong> · {month(data.fromMonth)}~{month(data.toMonth)} 계약</p>}
    <div className="housing-scroll" role="region" aria-label="주택 유형별·면적별 가격표" tabIndex={0}>
      <table className="housing-table">
        <caption>{deal==='monthly'?'월 임대료와 보증금':deal==='jeonse'?'전세 보증금':'매매 실거래가'}</caption>
        <thead><tr><th scope="col">주택 유형</th>{columns.map(c=><th scope="col" key={c}>{c}</th>)}</tr></thead>
        <tbody>{Object.entries(homes).map(([key,label])=>{
          const item=data?.homes.find(home=>home.home===key);
          return <tr key={key}><th scope="row">{label}<small>{key==='house'?'연면적':'전용면적'}</small></th>
            {!data ? <td colSpan={columns.length}>자료 미확인</td>
              : !item||item.unavailable ? <td colSpan={columns.length}>자료 조회 실패</td>
              : columns.map((_,i)=><Cell key={i} groups={item.groups.filter(g=>g.area===i)} limits={data.depositLimits}/>)}
          </tr>;
        })}</tbody>
      </table>
    </div>
    {deal==='monthly'&&<small>월세는 각 칸에서 거래가 가장 많은 보증금 구간을 먼저 표시합니다.</small>}
    {data?.homes.some(h=>h.unavailable)&&<p role="status">자료 조회에 실패한 유형이 있습니다.</p>}
    <p><small>출처 · <a href="https://rt.molit.go.kr/pt/gis/gis.do" target="_blank" rel="noreferrer">국토교통부 실거래가 공개시스템</a></small></p>
  </>;
}
