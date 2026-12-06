// AirQuality.am publishes these station AQI input ranges for PM2.5, PM10 and NO₂.
const ranges={
  'pm2.5':[[0,9],[9.1,35.4],[35.5,55.4],[55.5,125.4],[125.5,225.4]],
  pm10:[[0,54],[55,154],[155,254],[255,354],[355,424]],
  no2:[[0,53],[54,100],[101,360],[361,649],[650,1249]]
};
const levels=[[0,50],[51,100],[101,150],[151,200],[201,300]];
const symbols={'pm2.5':'PM2.5',pm10:'PM10',no2:'NO₂'};

export function estimateDominant(row,aqi) {
  if(!Number.isFinite(aqi))return null;
  const candidates=Object.entries(ranges).flatMap(([field,bands])=>{
    const value=row[field];
    if(!Number.isFinite(value)||value<0)return [];
    const scale=field==='pm2.5'?10:1;
    const truncated=Math.floor(value*scale)/scale;
    const index=bands.findIndex(([low,high])=>truncated>=low&&truncated<=high);
    if(index<0)return [{field,score:301}];
    const [low,high]=bands[index], [first,last]=levels[index];
    return [{field,score:Math.round(first+(last-first)*(truncated-low)/(high-low))}];
  });
  const highest=Math.max(...candidates.map(item=>item.score));
  // Provider aggregation/rounding may differ. Only label estimates consistent with its reported AQI.
  if(aqi>=301?(highest!==301||candidates.filter(item=>item.score===301).length!==1):Math.abs(highest-aqi)>1)return null;
  return candidates.filter(item=>item.score===highest).map(item=>symbols[item.field]).join(' / ')||null;
}
