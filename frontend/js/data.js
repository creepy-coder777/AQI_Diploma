const settings = { apiBase: document.querySelector('meta[name=airmenia-api-base]')?.content.trim() ?? '' };

async function json(url, options) {
  const response = await fetch(url,{signal:AbortSignal.timeout(12000),...options});
  if(!response.ok) throw Object.assign(new Error('Request failed'),{status:response.status});
  return response.json();
}
const cached = new Map();
function hourlyCache(key,load) {
  const existing=cached.get(key);
  if(existing && existing.until>Date.now()) return existing.request;
  const request=load().catch(error=>{cached.delete(key);throw error;});
  cached.set(key,{until:Date.now()+10*60000,request});
  return request;
}
export const publicJson = json;
export const archive = () => json(new URL('../data/archive.json',import.meta.url));
export const available = () => Boolean(settings.apiBase) || location.protocol==="http:" || location.protocol==="https:";
export const modelAvailable = () => Boolean(settings.apiBase);
export const api = (path,options={}) => {
  if(!available()) return Promise.reject(new Error('No backend configured'));
  return json(settings.apiBase.replace(/\/$/,'')+path,{credentials:'include',...options});
};
export const send = (path,method,body) => api(path,{
  method, headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
});
export const air = (lat,lon) => hourlyCache('air/'+lat+'/'+lon,()=>{
  const parameters=new URLSearchParams({latitude:lat,longitude:lon,
    current:'us_aqi,pm2_5,pm10,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone,us_aqi_pm2_5,us_aqi_pm10,us_aqi_carbon_monoxide,us_aqi_nitrogen_dioxide,us_aqi_sulphur_dioxide,us_aqi_ozone',
    hourly:'us_aqi,pm2_5',forecast_days:3,timeformat:'unixtime'});
  return json('https://air-quality-api.open-meteo.com/v1/air-quality?'+parameters);
});
export const weather = (lat,lon) => hourlyCache('weather/'+lat+'/'+lon,()=>{
  const parameters=new URLSearchParams({latitude:lat,longitude:lon,hourly:'temperature_2m,precipitation_probability,wind_speed_10m,relative_humidity_2m',
    forecast_days:3,timeformat:'unixtime'});
  return json('https://api.open-meteo.com/v1/forecast?'+parameters);
});

