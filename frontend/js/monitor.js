import {estimateDominant} from './aqi-estimate.js';
import {cities, pollutants, category, closestForecast, activityLevel} from './domain.js';

export const regions = Object.entries(cities).map(([id,[hy,en,lat,lon]])=>({id,hy,en,lat,lon,kind:'region'}));
export const distance = (a,b) => {
  const r = Math.PI / 180;
  const x = Math.sin((a.lat-b.lat)*r/2)**2 + Math.cos(a.lat*r)*Math.cos(b.lat*r)*Math.sin((a.lon-b.lon)*r/2)**2;
  return 12742*Math.asin(Math.sqrt(Math.min(1,x)));
};
const validPoint = row=>Number.isFinite(row.lat)&&Number.isFinite(row.lon);
export function catalog(hy,en) {
  const names = new Map((en?.regions??[]).map(row=>[row.slug,row.title]));
  const places = (hy?.regions??[]).filter(row=>!row.is_hidden).map(row=>({
    id:row.slug, hy:row.title,en:names.get(row.slug)??row.title,lat:row.map_latitude,
    lon:row.map_longitude,parent:row.city_slug,kind:'region', reading:observed(row)
  })).filter(validPoint);
  const stationNames = new Map((en?.stations??[]).map(row=>[row.id,row.title]));
  const stations = (hy?.stations??[]).map(row=>({
    id:String(row.id),hy:row.title,en:stationNames.get(row.id)??row.title,city:row.city,
    cityId:row.city_slug,lat:row.latitude,lon:row.longitude,kind:'station',reading:observed(row)
  })).filter(validPoint);
  return {regions:[...places,...regions.filter(row=>!places.some(place=>place.id===row.id))],stations};
}
export function locate(point,places,stations) {
  const closest = rows=>rows.map(row=>[row,distance(point,row)]).sort((a,b)=>a[1]-b[1])[0];
  const station = closest(stations.filter(row=>row.reading?.aqi!=null));
  const city = closest(places.filter(place=>!place.parent));
  return {kind:'point',...point,reference:station?.[1]<=3?station[0]:city?.[1]<=12?city[0]:null,
    nearby:city?.[1]<=12?city[0]:null};
}
const fields = {pm2_5:'pm2.5',pm10:'pm10',carbon_monoxide:'co',nitrogen_dioxide:'no2',sulphur_dioxide:'so2',ozone:'o3'};
export const validAqi = value=>category(value)?value:null;
const concentration = value=>Number.isFinite(value)&&value>=0?value:null;
export function observed(row) {
  if(!row) return null;
  const aqi = row.status==='offline'?null:validAqi(row.aqi);
  const pm = concentration(row['who_daily_pm2.5']);
  const keys = Object.entries(fields).filter(([,key])=>concentration(row[key])!==null);
  const candidate = estimateDominant(row,aqi);
  return {
    aqi, at:Number.isFinite(Date.parse(row.measurement_time))?row.measurement_time:null,
    source:'observed', dominant:typeof row.dominant_pollutant==='string'?row.dominant_pollutant:null,
    candidate, pm, count:row.station_count,
    pollutants:keys.map(([key,field])=>({key,value:row[field],unit:field==='no2'?'ppb':'µg/m³'}))
  };
}
export function modeled(row) {
  if(!row || validAqi(row.us_aqi)===null || !Number.isFinite(row.time))return null;
  const subs = Object.keys(fields).filter(key=>validAqi(row['us_aqi_'+key])===row.us_aqi);
  return {aqi:row.us_aqi,at:new Date(row.time*1000).toISOString(),source:'modeled',
    dominant:subs.map(key=>pollutants[key][0]).join(' / ')||null,
    pollutants:Object.keys(fields).filter(key=>concentration(row[key])!==null).map(key=>({key,value:row[key],unit:'µg/m³'}))};
}
const day = at=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Yerevan',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(at));
export function historyRows(history,period,archive=[]) {
  const key = {hour:'24h',day:'30d',week:'30d',month:'1y'}[period];
  const live = (history?.[key]??[]).filter(row=>Number.isFinite(Date.parse(row.timestamp)))
    .map(row=>({at:row.timestamp,aqi:validAqi(row.aqi),pm:concentration(row.avg_pm25)}));
  const fallback = archive.filter(([at])=>Number.isFinite(Date.parse(at)))
    .map(([at,pm,aqi])=>({at,aqi:validAqi(aqi),pm:concentration(pm)}));
  const useLive = live.some(row=>row.aqi!==null||row.pm!==null);
  const rows = (useLive?live:fallback).sort((a,b)=>Date.parse(a.at)-Date.parse(b.at));
  if (period==='hour')return {rows:rows.slice(-24),archived:!useLive};
  if (useLive&&period!=='week')return {rows,archived:false};
  const grouped = new Map();
  for(const row of rows){
    const date = day(row.at);
    const monday = new Date(date+'T00:00:00Z');
    monday.setUTCDate(monday.getUTCDate()-(monday.getUTCDay()+6)%7);
    const bucket = period==='week'?monday.toISOString().slice(0,10):period==='month'?date.slice(0,7)+'-01':date;
    if(!grouped.has(bucket))grouped.set(bucket,[]);
    grouped.get(bucket).push(row);
  }
  const mean = (values,key)=>{
    const numbers=values.map(row=>row[key]).filter(Number.isFinite);
    return numbers.length?numbers.reduce((sum,n)=>sum+n,0)/numbers.length:null;
  };
  return {rows:[...grouped].slice(period==='day'?-30:period==='week'?-5:-12).map(([at,values])=>
    ({at:at+'T00:00:00+04:00',aqi:mean(values,'aqi'),pm:mean(values,'pm'),samples:values.length})),archived:!useLive};
}
export function forecastRows(air,weather,now=Date.now()){
  const byTime = new Map((weather?.hourly?.time??[]).map((sec,index)=>[sec,index]));
  return closestForecast(air?.hourly,now,2).map(row=>{
    const index = byTime.get(Date.parse(row.at)/1000);
    const fields = weather?.hourly;
    return {...row,aqi:validAqi(row.aqi),temp:fields?.temperature_2m?.[index],
      rain:fields?.precipitation_probability?.[index],wind:fields?.wind_speed_10m?.[index],
      humidity:fields?.relative_humidity_2m?.[index]};
  });
}
export function plan(row,activity,sensitive){
  const air=activityLevel(row?.aqi,sensitive||activity==='play');
  if(air===null)return null;
  const weatherKnown=[row.temp,row.wind,row.rain].every(Number.isFinite);
  const rain=Number.isFinite(row.rain)&&row.rain>=({run:50,cycle:45,play:50}[activity]??65);
  const wind=Number.isFinite(row.wind)&&row.wind>=(activity==='cycle'?30:40);
  const temperature=Number.isFinite(row.temp)&&(row.temp<=0||row.temp>=(activity==='run'?29:32));
  return {air,rain,wind,temperature,weatherKnown,level:Math.max(air,wind||rain||temperature?1:0)};
}
