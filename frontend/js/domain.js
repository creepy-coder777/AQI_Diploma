export const cities = {
  yerevan: ['Երևան','Yerevan',40.18,44.51], gyumri: ['Գյումրի','Gyumri',40.79,43.85],
  vanadzor: ['Վանաձոր','Vanadzor',40.81,44.49], abovyan: ['Աբովյան','Abovyan',40.27,44.63],
  hrazdan: ['Հրազդան','Hrazdan',40.50,44.77], dilijan: ['Դիլիջան','Dilijan',40.74,44.87],
  tsaghkadzor: ['Ծաղկաձոր','Tsaghkadzor',40.53,44.72], sevan: ['Սևան','Sevan',40.55,44.96],
  berd: ['Բերդ','Berd',40.88,45.39]
};
export const pollutants = {
  pm2_5:['PM2.5','Մանր մասնիկներ','Fine particles','Ջեռուցում, այրում և տրանսպորտ','Heating, combustion and traffic'],
  pm10:['PM10','Ներշնչվող մասնիկներ','Inhalable particles','Ճանապարհային փոշի և շինարարություն','Road dust and construction'],
  carbon_monoxide:['CO','Ածխածնի մոնօքսիդ','Carbon monoxide','Վառելիքի թերի այրում','Incomplete fuel combustion'],
  nitrogen_dioxide:['NO₂','Ազոտի երկօքսիդ','Nitrogen dioxide','Տրանսպորտ և վառելիքի այրում','Traffic and combustion'],
  sulphur_dioxide:['SO₂','Ծծմբի երկօքսիդ','Sulfur dioxide','Ծծումբ պարունակող վառելիքի այրում','Combustion of sulfur-containing fuels'],
  ozone:['O₃','Գետնամերձ օզոն','Ground-level ozone','Արևի լույսի ազդեցությամբ մթնոլորտային ռեակցիաներ','Sunlight-driven atmospheric reactions']
};
export const categories = [
  [50,'#00a650','Լավ','Good'],[100,'#ffdf22','Միջին','Moderate'],
  [150,'#ff8b22','Վնասակար զգայուն խմբերի համար','Unhealthy for sensitive groups'],
  [200,'#d92d34','Վնասակար','Unhealthy'],[300,'#8544a4','Շատ վնասակար','Very unhealthy'],
  [Infinity,'#7e0023','Վտանգավոր','Hazardous']
];
export const category = value => Number.isFinite(value) && value >= 0
  ? categories.find(item => value <= item[0]) : null;

export function guidance(aqi,sensitive,hy) {
  const index = categories.indexOf(category(aqi));
  if (index < 0) return hy ? 'Ուղեցույցի համար անհրաժեշտ է AQI ցուցանիշ։' : 'An AQI value is needed for guidance.';
  if (index >= 5 || (index === 4 && sensitive)) return hy ? 'Հետաձգեք բացօթյա ֆիզիկական ակտիվությունը։' : 'Postpone outdoor physical activity.';
  if (index >= 4 || (index === 3 && sensitive)) return hy ? 'Խուսափեք երկարատև կամ ինտենսիվ ակտիվությունից։ Դիտարկեք այլ ժամ կամ ներսում տարբերակ։' : 'Avoid prolonged or intense activity. Consider another time or an indoor option.';
  if (index === 3 || (index === 2 && sensitive)) return hy ? 'Նվազեցրեք տևողությունն ու ծանրաբեռնվածությունը, հաճախ ընդմիջեք։' : 'Reduce duration and intensity, and take more breaks.';
  if (index >= 1 && sensitive) return hy ? 'Եթե մասնիկների նկատմամբ զգայուն եք, դիտարկեք ավելի կարճ կամ թեթև ակտիվություն։' : 'If sensitive to particles, consider shorter or lighter activity.';
  return hy ? 'Հետևեք օդի որակի փոփոխություններին։' : 'Check for changes in air quality.';
}
export function activityLevel(aqi,sensitive){
  const index = categories.indexOf(category(aqi));
  if(index < 0) return null;
  if(index >= 4 || (index >= 3 && sensitive)) return 2;
  return index >= 2 || (index === 1 && sensitive) ? 1 : 0;
}
export function nearestCity(latitude,longitude) {
  if(!Number.isFinite(latitude)||!Number.isFinite(longitude)) return null;
  const result=Object.entries(cities).map(([id,[,,lat,lon]])=>{
    const r=Math.PI/180;
    const a=Math.sin((lat-latitude)*r/2)**2+Math.cos(lat*r)*Math.cos(latitude*r)*Math.sin((lon-longitude)*r/2)**2;
    return [id,12742*Math.asin(Math.sqrt(Math.min(1,a)))];
  }).sort((a,b)=>a[1]-b[1])[0];
  return result[1]<=60 ? result[0] : null;
}
export function csv(records) {
  const encode = value => {
    let cell = String(value ?? '');
    if(typeof value === 'string' && /^[\s]*[=+\-@\t\r]/u.test(cell)) cell="'"+cell;
    return '"' + cell.replaceAll('"','""') + '"';
  };
  const keys = Object.keys(records[0] ?? {});
  return [keys,...records.map(row=>keys.map(key=>row[key]))].map(row=>row.map(encode).join(',')).join('\r\n');
}
export function closestForecast(hourly,now,days) {
  return (hourly?.time ?? []).map((seconds,index)=>({
    at:new Date(seconds*1000).toISOString(), aqi:hourly.us_aqi?.[index] ?? null
  })).filter(row=>Date.parse(row.at)>=now && Date.parse(row.at)<=now+days*86400000);
}
