import {coordinatePlot} from './visual-fallback.js';
import * as data from './data.js';
import {copy} from './copy.js';
import {pollutants,categories,category,guidance,csv} from './domain.js';
import {regions,catalog,locate,distance,observed,modeled,historyRows,forecastRows} from './monitor.js';

const main=document.querySelector('main');
const state={language:localStorage.getItem('airmenia.language')==='en'?'en':'hy',regions,stations:[],
  selection:null,status:'initial',period:'hour',metric:'aqi',activity:'walk',sensitive:false,user:null};
let map, selectedMarker, mapElement, markers, loadVersion=0, locationVersion=0, refreshTimer;
let catalogTask;
const hy=()=>state.language==='hy';
const say=(a,b)=>hy()?a:b;
const t=key=>say(...(copy[key]??[key,key]));
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const num=(value,digits=1)=>Number.isFinite(value)?new Intl.NumberFormat(state.language,{maximumFractionDigits:digits}).format(value):'—';
const format=(at,options)=>Number.isFinite(Date.parse(at))?new Intl.DateTimeFormat(hy()?'hy-AM':'en-GB',{timeZone:'Asia/Yerevan',...options}).format(new Date(at)):'—';
const date=at=>format(at,{dateStyle:'medium',timeStyle:'short'});
const hour=at=>format(at,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const name=place=>place?(hy()?place.hy:place.en)||place.hy||place.id:'';
const page=()=>location.hash.slice(1).split('?')[0]||'dashboard';
const status=message=>'<p class="status" id="status" role="status">'+(message??'')+'</p>';
const catLabel=aqi=>{const c=category(aqi);return c?say(c[2],c[3]):t('missing');};
const tint=aqi=>'style="--aq:'+ (category(aqi)?.[1]??'#aebec9')+'"';
const badge=aqi=>'<span class="badge" '+tint(aqi)+'><i class="dot"></i>'+catLabel(aqi)+'</span>';
const source='<a href="https://airquality.am/en/open-data">AirQuality.am</a>';
const cams='<a href="https://open-meteo.com/en/docs/air-quality-api">Open-Meteo / CAMS</a>';
const weatherSource='<a href="https://open-meteo.com/">Open-Meteo</a>';
const epa='<a href="https://www.airnow.gov/aqi/aqi-basics/using-air-quality-index/">US EPA / AirNow</a>';
const who='<a href="https://www.who.int/publications/b/59593">WHO</a>';
const lead=(title,subtitle='')=>'<div class="intro"><div><h1>'+title+'</h1>'+(subtitle?'<p class="muted">'+subtitle+'</p>':'')+'</div></div>';
const empty=message=>'<p class="empty">'+message+'</p>';
const link=(route,label)=>'<a class="button" href="#'+route+'">'+label+'</a>';
const icons={
  map:'<path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15m6-12v15"/>',
  target:'<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  plan:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4m8-4v4M3 10h18m-13 6 2 2 5-5"/>',
  export:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  shield:'<path d="m12 3 8 3v6c0 5-4 8-8 10-4-2-8-5-8-10V6zm-4 9 3 3 5-5"/>',
  air:'<path d="M3 8h13a3 3 0 1 0-3-3M3 12h17a2 2 0 1 1-2 2M3 16h9a2 2 0 1 1-2 2"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  particles:'<circle cx="7" cy="7" r="3"/><circle cx="17" cy="7" r="2"/><circle cx="16" cy="17" r="4"/><circle cx="6" cy="17" r="1"/>',
  search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>'
};
const icon=key=>'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[key]+'</svg>';

const selectedName=()=>state.selection?.kind==='point'
  ?state.selection.nearby ? say('Մոտակայքում՝ ','Near ')+name(state.selection.nearby) : say('Ընտրված կետ','Selected point')
  :name(state.selection);
const reference=()=>state.selection?.kind==='point'?state.selection.reference:state.selection;
const reading=()=>state.observation?.aqi!=null?state.observation:modeled(state.air?.current)??state.observation;
const hours=()=>forecastRows(state.air,state.weather);
const titleFor=r=>r?.source==='observed'?say('AirQuality.am · չափում','AirQuality.am · observation')
  :r?.source==='modeled'?say('CAMS · մոդելային գնահատում','CAMS · modeled estimate'):'';

function api(resource,locale=state.language){
  return data.publicJson('/api/airquality/'+locale+'/'+resource);
}
async function loadCatalog(){
  const [arm,eng]=await Promise.allSettled([api('stations.json','hy'),api('stations.json','en')]);
  if(arm.status==='fulfilled'||eng.status==='fulfilled'){
    const base=arm.value??eng.value;
    Object.assign(state,catalog(base,eng.value));
    state.catalogOnline=true;
    if(state.selection?.kind==='point')state.selection=locate(state.selection,state.regions,state.stations);
    refresh();
  }
}
function scheduleRefresh(){
  clearTimeout(refreshTimer);
  refreshTimer=setTimeout(async()=>{
    await loadCatalog();
    if(state.selection) loadSelection();
    else scheduleRefresh();
  },5*60*1000);
}
function select(place,focus=false){
  clearPlan();
  locationVersion++;
  Object.assign(state,{selection:place,status:'selected',observation:place.reading??null,
    history:null,air:null,weather:null,forecastState:'loading',historyState:'loading',hour:null});
  refresh();
  if(focus&&map)map.setView([place.lat,place.lon],place.kind==='region'?11:13);
  loadSelection();
}
function loadSelection(){
  const place=state.selection;
  if(!place)return;
  const version=++loadVersion;
  const ref=reference();
  const apply=(key,promise,onError=()=>null)=>promise.then(value=>{
    if(version!==loadVersion)return;
    state[key]=value;
    if(key==='air')state.forecastState=value?'ready':'missing';
    if(key==='history')state.historyState=value?'ready':'missing';
    refresh();
  },()=>{
    if(version!==loadVersion)return;
    state[key]=onError();
    if(key==='air')state.forecastState='missing';
    if(key==='history')state.historyState='missing';
    refresh();
  });
  const prefix=ref?ref.kind+'/'+encodeURIComponent(ref.id):null;
  if(prefix){
    if(ref.reading?.aqi!=null&&!state.observation)state.observation=ref.reading;
    apply('observation',api(prefix+'.json').then(observed),()=>ref.reading??state.observation);
    apply('history',api(prefix+'-history.json'));
  }else{
    state.observation=null;
    state.historyState='missing';
  }
  // GPS coordinates are rounded before requesting a regional model grid cell.
  const lat=Number(place.lat.toFixed(2)), lon=Number(place.lon.toFixed(2));
  apply('air',data.air(lat,lon));
  apply('weather',data.weather(lat,lon));
  scheduleRefresh();
}
function geolocate(){
  const version=++locationVersion;
  state.status='locating';
  refresh();
  const fail=()=>{
    if(version!==locationVersion)return;
    state.status='denied';
    refresh();
  };
  if(!navigator.geolocation){fail();return;}
  navigator.geolocation.getCurrentPosition(async({coords})=>{
    await catalogTask;
    if(version!==locationVersion)return;
    select(locate({lat:coords.latitude,lon:coords.longitude,gps:true},state.regions,state.stations),true);
  },fail,{timeout:10000,maximumAge:120000});
}
function municipality(){
  const place=state.selection;
  const city=place?.kind==='station'?place.city:place?.kind==='point'?name(place.nearby):null;
  return city&&city!==selectedName()?city:'';
}
function issueText(aqi){
  const impacts=[
    ['Օդի աղտոտումից առողջական ռիսկը ցածր է։','Health risk from air pollution is low.'],
    ['Օդի աղտոտման նկատմամբ հատկապես զգայուն մարդիկ կարող են զգալ ազդեցությունը։','People unusually sensitive to air pollution may be affected.'],
    ['Զգայուն խմբերի մոտ կարող են առաջանալ ախտանշաններ։','Sensitive groups may experience symptoms.'],
    ['Ազդեցությունը հնարավոր է բոլորի մոտ, հատկապես զգայուն խմբերում։','Everyone may be affected, especially sensitive groups.'],
    ['Առողջական ազդեցության ռիսկն աճում է բոլորի համար։','The risk of health effects increases for everyone.'],
    ['Առողջության արտակարգ նախազգուշացում։','Emergency health warning.']
  ];
  const item=impacts[categories.indexOf(category(aqi))];
  return item?say(...item):'';
}
function aqiScale(aqi){
  return '<div class="aq-scale" aria-label="US AQI">'+categories.map(([limit,color,a,b],i)=>
    '<span style="--aq:'+color+'" '+(category(aqi)===categories[i]?'class="active"':'')+' title="'+say(a,b)+'">'+(Number.isFinite(limit)?limit:'301+')+'</span>').join('')+'</div>';
}
function widget(){
  const r=reading();
  const place=state.selection;
  const ref=reference();
  const proximity=place?.kind==='point'&&r?.source==='observed'&&ref
    ?'<p class="context">'+say('Մոտակա դիտարկում՝ ','Nearby observation: ')+esc(name(ref))+' · '+num(distance(place,ref))+' km</p>':'';
  const ratio=Number.isFinite(r?.pm)?num(r.pm/15,2)+'× PM2.5 · '+say('ԱՀԿ 24-ժամյա ուղենիշի նկատմամբ (15 µg/m³)','WHO 24-hour guideline (15 µg/m³)'):'';
  const fresh=r?.at&&Date.now()-Date.parse(r.at)>3*3600000;
  const helper=state.status==='denied'?say('Տեղադրությունը հասանելի չէ։ Որոնեք կամ ընտրեք քարտեզից։','Location unavailable. Search or choose a map point.')
    :state.status==='locating'?say('Որոշվում է տեղադրությունը…','Finding your location…')
    :place?(state.forecastState==='loading'?t('loading'):say('Ընթացիկ AQI տվյալ չկա։','Current AQI is unavailable.')):say('Ընտրեք բնակավայր կամ միացրեք տեղադրությունը։','Choose a location or enable geolocation.');
  return '<section class="location-card surface" aria-live="polite" '+tint(r?.aqi)+'><div class="widget-top"><div>'+icon('target')+' '+(place?.gps?t('location'):say('Ընտրված տեղադրություն','Selected location'))+'</div>'
    +'<button class="icon-button no-print" data-locate title="'+t('location')+'" aria-label="'+t('location')+'">'+icon('target')+'</button></div>'
    +'<h2>'+esc(selectedName()||say('Բնակավայր ընտրված չէ','No location selected'))+'</h2>'
    +(municipality()?'<p class="context">'+esc(municipality())+'</p>':'')+proximity
    +(r?.aqi==null?empty(helper):'<div class="reading"><strong>'+num(r.aqi,0)+'</strong><span>US AQI</span></div>'+badge(r.aqi)+aqiScale(r.aqi)
      +'<div class="widget-meta"><p>'+icon('clock')+' '+date(r.at)+(fresh?' · '+say('հնացած տվյալ','stale reading'):'')+'</p>'
      +(r.dominant||r.candidate?'<p>'+icon('particles')+' '+esc(r.dominant??r.candidate)+' · '+(r.dominant?t('dominant'):say('հնարավոր գերակշռող աղտոտիչ','possible dominant pollutant'))+'</p>':'')
      +'<p>'+titleFor(r)+'</p></div><div class="health-inline"><strong>'+issueText(r.aqi)+'</strong><p>'+guidance(r.aqi,state.sensitive,hy())+'</p>'
      +(ratio?'<p class="ratio">'+ratio+'</p>':'')+'</div>')
    +(state.status==='denied'&&r?.aqi!=null?'<p class="context">'+helper+'</p>':'')+'</section>';
}
function placeSearch(){
  return '<form class="place-picker no-print" id="place-picker" role="search"><label for="place-search">'+icon('search')+' '+say('Բնակավայր կամ կայան','City or station')+'</label>'
    +'<div class="picker-input"><input id="place-search" type="search" autocomplete="off" placeholder="'+say('Որոնել անունով','Search by name')+'" aria-controls="place-results"><button type="submit" class="primary">'+say('Որոնել','Search')+'</button></div>'
    +'<div id="place-results" class="place-results" hidden></div></form>';
}
function bindSearch(){
  const form=main.querySelector('#place-picker');
  if(!form)return;
  const field=form.querySelector('input');
  const out=form.querySelector('#place-results');
  const all=[...state.regions,...state.stations];
  const show=()=>{
    const key=field.value.trim().toLocaleLowerCase();
    const matches=all.filter(p=>[p.hy,p.en,p.id,p.city].some(value=>String(value??'').toLocaleLowerCase().includes(key))).slice(0,12);
    out.hidden=!key;
    out.innerHTML=matches.map(p=>'<button type="button" data-result="'+all.indexOf(p)+'">'+esc(name(p))+(p.city?' · '+esc(p.city):'')+'</button>').join('')
      ||'<p>'+say('Համընկնում չգտնվեց։','No matching places.')+'</p>';
    return matches;
  };
  field.oninput=show;
  field.onkeydown=event=>{if(event.key==='Escape')out.hidden=true;};
  form.onsubmit=event=>{event.preventDefault();const matches=show();if(field.value.trim()&&matches.length)select(matches[0],true);};
  out.onclick=event=>{const button=event.target.closest('[data-result]');if(button)select(all[button.dataset.result],true);};
}
function mapPanel(){
  return '<section class="map-panel surface"><div class="section-head"><div><h2>'+icon('map')+' '+t('map')+'</h2><p class="muted">'
    +say('Ընտրեք բնակավայր, կայան կամ քարտեզի կետ։','Choose a city, station or map point.')+'</p></div>'+placeSearch()+'</div>'
    +'<div id="map-slot"></div><div class="map-foot">'+aqiScale(null)+'<p class="source">'+(state.catalogOnline?source:(state.stations.length?say('Կայանները՝ պահված արխիվից։','Stations from the local archive.')+' · '+source:say('Կայանների ընթացիկ շերտը հասանելի չէ։','Live station layer is unavailable.')))+'</p></div></section>';
}
let lastMapCatalog;
function renderMap(){
  const slot=main.querySelector('#map-slot');
  if(!slot){
    if(map)map.remove();
    map=mapElement=selectedMarker=markers=lastMapCatalog=null;
    return;
  }
  if(!mapElement){
    mapElement=document.createElement('div');
    mapElement.id='map';
    mapElement.setAttribute('aria-label',t('map'));
    slot.append(mapElement);
    if(globalThis.L){
      const place=state.selection;
      map=L.map(mapElement,{scrollWheelZoom:false}).setView(place?[place.lat,place.lon]:[40.25,44.85],place?11:8);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,crossOrigin:true,
        attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(map);
      markers=L.layerGroup().addTo(map);
      map.on('click',({latlng})=>select(locate({lat:latlng.lat,lon:latlng.lng},state.regions,state.stations)));
    }
  }else slot.append(mapElement);
  if(!map){
    const places=[...state.regions,...state.stations].map(p=>({...p,name:name(p),aqi:(p.reading??p.archiveReading)?.aqi}));
    coordinatePlot(mapElement,places,{label:p=>p.name,color:p=>category(p.aqi)?.[1]??'#aebec9',
      dots:p=>num(p.aqi,0),notice:say('Քարտեզային ֆոնը հասանելի չէ։ Ընտրեք վայր որոնումից։','Basemap unavailable. Use search to select a place.'),
      detail:p=>p.name+' · '+num(p.aqi,0),onSelect:p=>select(p)});
    return;
  }
  if(lastMapCatalog!==state.stations){
    markers.clearLayers();
    for(const place of [...state.regions,...state.stations]){
      const r=place.reading??place.archiveReading, aqi=r?.aqi;
      const marker=L.marker([place.lat,place.lon],{title:name(place)+' · '+num(aqi,0)+' · '+date(r?.at),alt:name(place),zIndexOffset:place.kind==='region'?500:0,
        icon:L.divIcon({className:'aq-marker '+place.kind,iconSize:[32,32],iconAnchor:[16,16],
          html:'<span '+tint(aqi)+' class="'+(aqi>150?'light':'')+'">'+num(aqi,0)+'</span>'})}).addTo(markers);
      marker.on('click',()=>select(place));
    }
    lastMapCatalog=state.stations;
  }
  if(selectedMarker)selectedMarker.remove();
  selectedMarker=state.selection?L.circleMarker([state.selection.lat,state.selection.lon],{radius:21,color:'#0f4c81',weight:3,
    fill:false,interactive:false}).addTo(map):null;
  map.invalidateSize({pan:false});
}
function pollutantPanel(withDetails=false){
  const r=reading();
  return '<section class="surface block"><div class="section-head"><h2>'+icon('particles')+' '+t('pollutants')+'</h2><p class="source">'+titleFor(r)+'</p></div>'
    +'<div class="tiles">'+Object.entries(pollutants).map(([key,[symbol,a,b,originArm,originEn]])=>{
      const p=r?.pollutants.find(item=>item.key===key);
      const highlight=p&&(r.dominant||r.candidate)?.includes(symbol);
      return '<article class="tile" '+tint(highlight?r.aqi:null)+'><small>'+say(a,b)+'</small><strong>'+symbol+'</strong><span>'+(p?num(p.value)+' '+p.unit:'—')+'</span>'
        +(withDetails?'<details class="pollutant-details"><summary>'+say('Մանրամասներ','Details')+'</summary><dl>'
          +'<dt>'+say('Աղբյուրներ','Sources')+'</dt><dd>'+say(originArm,originEn)+'</dd>'
          +'<dt>'+say('Ազդեցություն','Health effects')+'</dt><dd>'+say(...impacts[key])+'</dd></dl></details>':'')
        +'</article>';
    }).join('')+'</div>'+(withDetails?airSummary(r):'')+'</section>';
}
function airSummary(reading){
  const aqi=reading?.aqi;
  const heading='<h3>'+say('Օդի որակի ամփոփում','Air quality summary')+'</h3>';
  if(!category(aqi))return '<aside class="air-summary">'+heading+'<p>'+say(
    'Այս վայրի համար AQI-ն հասանելի չէ։ Ստուգեք մյուս կայանները կամ ավելի ուշ թարմացրեք տվյալները։',
    'AQI is unavailable for this location. Check nearby stations or try again later.')+'</p></aside>';
  const sensitive=state.sensitive||Boolean(state.user?.sensitiveGroup);
  const isStale=Date.now()-Date.parse(reading.at)>3*3600000;
  const steps=aqi>150?say('Բարձր աղտոտված ժամերին ընտրեք ներսում ակտիվություն կամ վերահաշվարկեք ժամը պլանավորիչով։',
    'During high-pollution hours, consider an indoor activity or use the planner to find another time.')
    :say('Բացօթյա ակտիվություն ընտրելիս ստուգեք ժամային կանխատեսումը և դիտարկեք ավելի ցածր AQI ունեցող ժամը։',
      'Before outdoor activity, check the hourly forecast and look for a lower-AQI time.');
  return '<aside class="air-summary" '+tint(aqi)+'>'+heading+'<div>'+badge(aqi)+'<span>US AQI '+num(aqi,0)+'</span></div>'
    +(isStale?'<p>'+say('Ամփոփումը հիմնված է վերջին հասանելի՝ հնացած դիտարկման վրա։','This summary uses the last available, stale reading.')+'</p>':'')
    +'<p>'+issueText(aqi)+'</p><p>'+guidance(aqi,sensitive,hy())+'</p><p>'+steps+'</p>'
    +'<p class="source">'+epa+' · '+who+'</p></aside>';
}
const periodLabels={hour:['Ժամային','Hourly'],day:['Օրական','Daily'],week:['Շաբաթական','Weekly'],month:['Ամսական','Monthly']};
function selectedHistory(){
  const ref=reference();
  const backup=ref?.kind==='region'?state.archive?.city?.[ref.id]??[]:
    ref?.archiveReading?[[ref.archiveReading.at,ref.archiveReading.pm25,ref.archiveReading.aqi]]:[];
  return historyRows(state.history,state.period,backup);
}
function bucketDate(at){
  if(state.period==='hour')return hour(at);
  if(state.period==='month')return format(at,{month:'short',year:'numeric'});
  return format(at,{day:'numeric',month:'short'});
}
function historyPanel(){
  const {rows,archived}=selectedHistory();
  const isAqi=state.metric==='aqi';
  const values=rows.map(row=>isAqi?row.aqi:row.pm);
  const has=values.some(Number.isFinite);
  const maximum=Math.max(isAqi?50:10,...values.filter(Number.isFinite));
  const recent=rows.filter((row,i)=>Number.isFinite(values[i])).at(-1);
  const recentAqi=recent?.aqi;
  return '<section class="surface block history" '+tint(recentAqi)+'><div class="section-head"><div><h2>'+icon('clock')+' '+t('archive')+'</h2><p class="muted">'
    +esc(name(reference())||selectedName())+'</p></div>'+(recent?badge(recentAqi):'')+'</div>'
    +'<div class="tabs no-print">'+Object.entries(periodLabels).map(([key,labels])=>'<button class="tab" data-period="'+key+'" aria-pressed="'+(state.period===key)+'">'+say(...labels)+'</button>').join('')
    +'<button id="metric" class="tab">'+(isAqi?'PM2.5':'US AQI')+'</button></div>'
    +(has?'<p class="chart-heading">'+(isAqi?'US AQI':'PM2.5 (µg/m³)')+'</p><div class="history-chart" aria-label="'+t('trend')+'">'
      +rows.map((row,i)=>'<button type="button" class="bar" '+tint(row.aqi)+' data-history-index="'+i+'" title="'+esc(date(row.at)+' · '+num(values[i]))+'" aria-label="'+esc(date(row.at)+' · '+num(values[i]))+'"><span style="--height:'+(
        Number.isFinite(values[i])?Math.max(2,values[i]/maximum*100):0)+'%"></span><small>'+bucketDate(row.at)+'</small></button>').join('')+'</div>'
      +'<div class="chart-axis"><span>'+bucketDate(rows[0].at)+'</span><span>'+bucketDate(rows.at(-1).at)+'</span></div>'
      +'<p id="history-value" class="history-value" aria-live="polite">'+bucketDate(recent.at)+' · '+num(isAqi?recent.aqi:recent.pm)+'</p>'
      +(state.period==='day'?'<div class="calendar-grid">'+rows.map((row,i)=>'<button class="calendar-cell" '+tint(row.aqi)+' data-history-index="'+i+'" title="'+esc(bucketDate(row.at))+'"><small>'+bucketDate(row.at)+'</small><strong>'+num(values[i],0)+'</strong></button>').join('')+'</div>':'')
      +'<p class="source">'+source+' · '+(archived?say('Պահված արխիվ · PM2.5 ենթաինդեքս','Local archive · PM2.5 sub-index'):say('Աղբյուրի պատմական տվյալներ','Provider history'))+
        (state.period==='week'||archived&&state.period!=='hour'?' · '+say('Միջինը՝ հասանելի արժեքներով','Mean of available values'):'')+'</p>'
      :empty(state.selection&&state.historyState==='loading'?t('loading'):t('noArchive')) )+'</section>';
}
function forecastPanel(){
  const rows=hours();
  let previousDay='';
  return '<section class="surface block"><div class="section-head"><div><h2>'+icon('air')+' '+say('Ժամային կանխատեսում','Hourly forecast')+'</h2><p class="muted">'+esc(selectedName())+'</p></div>'+(page()==='dashboard'||page()==='map'?link('forecast',t('forecast')):'')+'</div>'
    +(rows.length?'<div class="forecast-strip" tabindex="0" aria-label="'+t('forecast')+'">'+rows.map(row=>{
      const localDay=format(row.at,{weekday:'short',day:'numeric',month:'short'});
      const dayLabel=localDay===previousDay?'':localDay;
      previousDay=localDay;
      return '<article class="forecast-hour" '+tint(row.aqi)+'><small>'+dayLabel+'</small><strong>'+hour(row.at)+'</strong>'
        +'<b class="aqi-chip">'+num(row.aqi,0)+'</b><small>'+catLabel(row.aqi)+'</small><p>'+num(row.temp,0)+' °C · '+num(row.rain,0)+'%</p>'
        +(issueText(row.aqi)?'<button type="button" class="forecast-impact" data-impact="'+esc(issueText(row.aqi))+'" data-impact-hour="'+hour(row.at)+'" aria-pressed="false">'+say('Ազդեցություն','Impact')+'</button>':'')+'</article>';
    }).join('')+'</div><div class="forecast-impact-note" aria-live="polite">'+say('Ժամի ազդեցությունը տեսնելու համար ընտրեք համապատասխան հուշումը։','Select an hour’s impact control to see details.')+'</div><p class="source">'+cams+' · '+weatherSource+' · '+say('Ջերմաստիճան և տեղումների հավանականություն։ Ժամերը՝ Երևանի ժամային գոտով։','Temperature and precipitation probability. Times shown in Asia/Yerevan.')+'</p>'
    :empty(state.forecastState==='loading'?t('loading'):say('Ընտրված տեղադրության համար կանխատեսում չկա։','Forecast unavailable for the selected location.')) )+'</section>';
}
function dashboard(){
  main.innerHTML=lead(say('Օդի որակ Հայաստանում','Air quality in Armenia'))+
    '<div class="overview map-overview">'+mapPanel()+widget()+'</div>'+
    pollutantPanel(true)+forecastPanel()+historyPanel();
}
function planner(){
  const title=lead(t('planner'),say('Գտեք բացօթյա ակտիվության համար ավելի բարենպաստ միջակայք։','Find a more favorable time window for outdoor activity.'));
  if(!state.user){
    main.innerHTML=title+'<section class="surface block wide"><p>'+say('Պլանավորիչն օգտագործելու համար մուտք գործեք կամ գրանցվեք։','Sign in or register to use the activity planner.')+'</p>'
      +'<div class="actions">'+link('login?planner',t('login'))+link('register?planner',t('register'))+'</div></section>';
    return;
  }
  const rows=hours();
  const duration=state.duration??1;
  const result=state.planResult;
  const profileActive=Boolean(state.user.sensitiveGroup);
  main.innerHTML=title+'<div class="planner-layout"><section class="surface block"><h2>'+
    esc(selectedName()||say('Բնակավայր ընտրված չէ','No location selected'))+'</h2>'+placeSearch()
    +'<div class="actions"><button type="button" data-locate>'+icon('target')+' '+t('location')+'</button>'+link('map',say('Ընտրել քարտեզից','Choose on map'))+'</div>'
    +'<div class="activity-grid">'+['walk','run','cycle','play','stroll'].map(key=>'<button class="tab" data-activity="'+key+'" aria-pressed="'+(key===state.activity)+'">'+t(key)+'</button>').join('')+'</div>'
    +'<label class="check"><input type="checkbox" id="sensitive" '+(state.sensitive||profileActive?'checked':'')+' '+(profileActive?'disabled':'')+'> '+t('sensitivity')+'</label>'
    +link('profile',t('profile'))
    +'<label for="plan-duration">'+say('Ակտիվության տևողություն','Activity duration')+'</label><select id="plan-duration">'
    +[1,2,3,4].map(value=>'<option value="'+value+'" '+(value===duration?'selected':'')+'>'+value+say(' ժամ',' h')+'</option>').join('')+'</select>'
    +'<button class="primary" id="calculate-plan" '+(!rows.length||state.planning?'disabled':'')+'>'+say('Հաշվել միջակայքը','Find a time window')+'</button></section>'
    +'<section class="surface block plan-result" aria-live="polite" '+tint(result?.worstAqi)+'>'
    +(result?'<h2>'+say('Առաջարկվող միջակայք','Recommended time window')+'</h2><p><strong>'+date(result.start)+' → '+date(result.end)+'</strong></p>'
      +'<p>'+say('Միջակայքի ամենաբարձր US AQI՝ ','Highest US AQI in the window: ')+num(result.worstAqi,0)+'</p>'+badge(result.worstAqi)
      +(result.caution?'<p>'+say('Պայմանները զգուշություն են պահանջում։ Դիտարկեք ներսում ակտիվությունը։','Conditions warrant caution. Consider an indoor activity.')+'</p>':'')
      +'<div class="table-wrap"><table><thead><tr><th>'+t('time')+'</th><th>AQI</th><th>°C</th><th>'+say('Տեղումներ','Rain')+'</th><th>'+say('Քամի','Wind')+'</th><th>'+say('Խոնավություն','Humidity')+'</th></tr></thead><tbody>'
      +result.rows.map(row=>'<tr>'+[hour(row.at),num(row.aqi,0),num(row.temp),num(row.rain)+'%',num(row.wind)+' km/h',num(row.humidity)+'%'].map(value=>'<td>'+value+'</td>').join('')+'</tr>').join('')
      +'</tbody></table></div><p class="source">'+cams+' · '+weatherSource+' · '+epa+'</p>'
      :empty(state.planning?t('loading'):state.planError?t('failure'):state.planResult===null?say(
        'Առաջիկա 48 ժամում այս տևողությամբ համապատասխան միջակայք չի գտնվել։ Փորձեք ավելի կարճ ակտիվություն կամ ներսում տարբերակ։',
        'No suitable interval of this length was found in the next 48 hours. Try a shorter activity or consider an indoor option.')
        :!rows.length?say('Ընտրեք կանխատեսում ունեցող վայր։','Choose a location with a forecast.'):say('Նշեք տևողությունը և գործարկեք հաշվարկը։','Set the duration and run the calculation.')) )
    +'</section></div>';
  const calculate=main.querySelector('#calculate-plan');
  calculate.onclick=async()=>{
    const version=++planVersion;
    state.planning=true;
    state.planResult=undefined;
    state.planError=false;
    refresh();
    try{
      const payload=await data.send('/api/planner','POST',{activity:state.activity,duration,
        sensitive:state.sensitive,rows});
      if(version===planVersion)state.planResult=payload.interval;
    }catch(error){
      if(version!==planVersion)return;
      if(error.status===401)state.user=null;
      else state.planError=true;
    }finally{
      if(version===planVersion){state.planning=false;refresh();}
    }
  };
}
let planVersion=0;
function clearPlan(){
  planVersion++;
  state.planResult=undefined;
  state.planError=false;
  state.planning=false;
}

const impacts = {
  pm2_5:['Կարող է թափանցել թոքերի խոր շերտեր և ազդել շնչառական ու սրտանոթային համակարգերի վրա։','Can penetrate deep into the lungs and affect the respiratory and cardiovascular systems.'],
  pm10:['Կարող է գրգռել շնչուղիները և սրել շնչառական խնդիրները։','Can irritate airways and aggravate respiratory conditions.'],
  carbon_monoxide:['Նվազեցնում է արյան՝ թթվածին տեղափոխելու կարողությունը։','Reduces the capacity of blood to carry oxygen.'],
  nitrogen_dioxide:['Կարող է գրգռել շնչուղիները և սրել ասթմայի ախտանշանները։','Can irritate airways and worsen asthma symptoms.'],
  sulphur_dioxide:['Կարող է դժվարացնել շնչառությունը, հատկապես ասթմա ունեցողների մոտ։','Can make breathing more difficult, particularly for people with asthma.'],
  ozone:['Կարող է առաջացնել հազ և գրգռել շնչուղիները՝ հատկապես ակտիվ շարժման ժամանակ։','Can cause coughing and irritate airways, especially during exertion.']
};
function about(){
  main.innerHTML=lead(say('Նախագծի մասին','About the project'))+
    '<section class="about-hero surface">'+icon('air')+'<div><h2>Airmenia</h2><p>'+say(
      'Airmenia-ն դիպլոմային նախագիծ է, որը մեկ քարտեզում միավորում է Հայաստանի օդի որակի դիտարկումները, պատմական շարքերը և ժամային կանխատեսումները։ Նպատակն է հեշտացնել աղտոտվածության փոփոխությունների ուսումնասիրությունն ու բացօթյա ակտիվության պլանավորումը։',
      'Airmenia is a diploma project bringing Armenian air-quality observations, historical series, and hourly forecasts into one map. It supports the study of pollution patterns and planning of outdoor activities.')+'</p></div></section>'
    +'<section class="surface block"><h2>US AQI</h2><p>'+say('AQI-ն օդի աղտոտվածության և առողջական ռիսկի հաղորդման միավորազուրկ ցուցիչ է։ Վեց գույները համապատասխանում են US EPA-ի ռիսկի կատեգորիաներին։ Կոնցենտրացիաներն ունեն առանձին չափման միավորներ և միջինացման ժամանակահատվածներ։',
      'AQI is a unitless index for communicating air pollution and health risk. The six colors match the US EPA risk categories. Concentrations have their own units and averaging periods.')+'</p>'+aqiScale(null)
    +'<div class="legend">'+categories.map(([limit,color,arm,en],index)=>'<span '+tint(limit===Infinity?301:limit)+' class="badge"><i class="dot"></i>'+[0,51,101,151,201,301][index]+'–'+(limit===Infinity?'500+':limit)+' '+say(arm,en)+'</span>').join('')+'</div><p class="source">'+epa+'</p></section>'
    +'<section class="surface block"><h2>'+t('pollutants')+'</h2>'
    +'<figure class="particle-scale" aria-label="'+say('Մասնիկների չափերի համեմատություն','Particle diameter comparison')+'"><div><i class="particle pm10"></i><span>PM10 · 10 µm</span></div><div><i class="particle pm25"></i><span>PM2.5 · 2.5 µm</span></div><figcaption>'+say('Շրջանները պատկերում են երկու խմբերի վերին չափային սահմանները՝ ըստ տրամագծի։','Circles compare the upper size bounds by diameter.')+'</figcaption></figure><div class="about-grid">'+Object.entries(pollutants).map(([key,[symbol,arm,en,originArm,originEn]])=>
      '<article class="tile"><div class="pollutant-symbol">'+icon(key.startsWith('pm')?'particles':'air')+' '+symbol+'</div><h3>'+say(arm,en)+'</h3><p>'+say(originArm,originEn)+'</p><p>'+say(...impacts[key])+'</p></article>').join('')+'</div><p class="source">'+who+'</p></section>'
    +'<section class="surface block"><h2>'+icon('shield')+' '+say('Ինչպես նվազեցնել ազդեցությունը','Reducing exposure')+'</h2><ul class="advice">'
    +'<li>'+say('Դիտեք ձեր տեղադրության ընթացիկ ցուցանիշն ու սպասվող ժամային փոփոխությունը։','Check current and forecast air quality for your location.')+'</li>'
    +'<li>'+say('Բարձր AQI-ի դեպքում կրճատեք ինտենսիվ բացօթյա ակտիվության տևողությունը կամ ընտրեք ավելի մեղմ ժամ։','When AQI is high, shorten intense outdoor activity or choose a better hour.')+'</li>'
    +'<li>'+say('Զգայուն խմբերը կարող են օգտվել տվյալ կատեգորիայի AirNow ուղեցույցից։','Sensitive groups can use the AirNow guidance for the displayed category.')+'</li></ul>'
    +'<p class="source">'+epa+' · '+who+'</p></section>';
}
function privacy(){
  main.innerHTML=lead(say('Գաղտնիություն','Privacy'))+'<section class="surface block wide">'
    +'<h2>'+icon('target')+' '+t('location')+'</h2><p>'+say('Կայքը բացվելիս դիտարկիչից խնդրում է միանգամյա տեղադրություն։ Ճշգրիտ GPS կոորդինատները մնում են բաց ներդիրի հիշողության մեջ։ Open-Meteo-ին ուղարկվում է 0.01° ճշտությամբ կլորացված կետը։ Տեղադրությունը կարելի է ընտրել նաև որոնումից կամ քարտեզից։','The browser asks for one location fix on entry. Exact GPS coordinates stay in the current tab’s memory. Open-Meteo receives the point rounded to 0.01°. Search and map selection are also available.')+'</p>'
    +'<h2>'+say('Աղբյուրներ և տեղային պահպանում','Sources and local storage')+'</h2><p>'+say('AirQuality.am-ը ստանում է միայն կայանի կամ տարածքի նույնացուցիչը։ OpenStreetMap-ը տրամադրում է դիտվող տարածքի քարտեզային սալիկները։ Կայքը տեղային պահոցում հիշում է լեզուն։ Հաշվետվությունը ձևավորվում է ձեր դիտարկիչում։','AirQuality.am receives the station or region identifier. OpenStreetMap supplies map tiles for the area in view. The site remembers your language locally. Reports are prepared in the browser.')+'</p>'
    +'<h2>'+say('Հաշիվ և առողջական պատասխաններ','Account and health answers')+'</h2><p>'+say(
      'Տեղային բազան պահում է էլ․ հասցեն, գաղտնաբառի սոլթավորված հեշը և առողջական հարցերի միայն այն պատասխանները, որոնք ընտրել եք տրամադրել։ Մուտքը պահպանվում է դիտարկիչի նիստի քուքիով։',
      'The local database stores your email, a salted password hash, and only the health answers you choose to provide. A browser session cookie keeps you signed in.')+'</p>'
    +'<p>'+say('Առողջական պատասխաններն օգտագործվում են պլանավորիչում՝ բացօթյա ակտիվության ժամերն ըստ զգայունության համեմատելու համար։ Օդի որակի և եղանակի աղբյուրներին դրանք չեն փոխանցվում։',
      'Health answers are used by the planner to compare outdoor activity times with sensitivity in mind. Air-quality and weather providers do not receive them.')+'</p>'
    +'<h2>'+say('Փոխել կամ հեռացնել պատասխանները','Change or clear your answers')+'</h2><p>'+say('Հաշվի էլ․ հասցեն և ձեր նշած ընտրովի առողջական նախընտրությունները պահվում են տեղային տվյալների բազայում։ Պատասխանը հեռացնելու համար պրոֆիլում ընտրեք «Նախընտրում եմ չպատասխանել» և պահպանեք։','The account email and any optional health preferences you provide are stored in the local database. To clear an answer, select Prefer not to answer in your profile and save.')+'</p><p>'+link(state.user?'profile':'login',state.user?t('profile'):t('login'))+'</p></section>';
}
function forecastPage(){
  const id=reference()?.kind==='region'?reference().id:reference()?.cityId;
  const local=state.archive?.evaluation?.filter(row=>row.city===id)??[];
  main.innerHTML=lead(t('forecast'))+forecastPanel()+
    (local.length?'<section class="surface block"><h2>'+t('historicalEvaluation')+' · PM2.5</h2>'
      +'<p class="source">'+say('Տեղական մոդելի թեստային սխալները (µg/m³)՝ ըստ հորիզոնի։','Local model test errors (µg/m³) by horizon.')+'</p>'
      +'<div class="table-wrap"><table><thead><tr><th>h</th><th>Model</th><th>MAE</th><th>RMSE</th><th>Bias</th><th>n</th></tr></thead><tbody>'
      +local.map(row=>'<tr>'+[row.horizon,row.model,num(Number(row.mae),2),num(Number(row.rmse),2),num(Number(row.bias),2),row.n].map(value=>'<td>'+esc(value)+'</td>').join('')+'</tr>').join('')
      +'</tbody></table></div></section>':'')
    +(data.modelAvailable()&&['yerevan','gyumri'].includes(id)?'<section class="surface block"><h2>'
      +say('Տեղական մոդելի կանխատեսում','Local model forecast')+' · PM2.5</h2><div id="local-forecast">'+t('loading')+'</div></section>':'');
  const output=main.querySelector('#local-forecast');
  if(!output)return;
  data.api('/api/cities/'+id+'/forecast').then(payload=>{
    if(!output.isConnected)return;
    const results=payload.forecasts??[];
    output.innerHTML=results.length?'<ul class="advice">'+results.map(row=>'<li><strong>+'+
      esc(row.horizon_hours)+' h</strong> · '+date(row.target_end_utc)+' · '+
      (row.status==='ok'&&Number.isFinite(row.pm25_ug_m3)?num(row.pm25_ug_m3)+' µg/m³':t('missing'))+'</li>').join('')+'</ul>':empty(t('missing'));
  }).catch(()=>{output.textContent=t('failure');});
}
function download(name,body,type){
  const url=URL.createObjectURL(new Blob([body],{type}));
  const anchor=document.createElement('a');
  anchor.href=url;
  anchor.download=name;
  anchor.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function openReport(){
  document.querySelector('#report')?.remove();
  const report=document.createElement('dialog');
  report.id='report';
  const r=reading();
  const {rows,archived}=selectedHistory();
  const forecasts=hours().slice(0,24);
  const payload={location:selectedName(),source:r?.source??null,reading:r??null,
    period:state.period,historySource:archived?'local archive':'AirQuality.am',history:rows,forecasts,
    guidance:r?.aqi!=null?guidance(r.aqi,state.sensitive,hy()):null};
  report.innerHTML='<div class="report-controls no-print"><button class="primary" data-file="pdf">PDF</button><button data-file="csv" '+(rows.length?'':'disabled')+'>CSV</button><button data-file="json">JSON</button>'
    +'<button data-file="close">'+say('Փակել','Close')+'</button></div><div class="report-body"><h2>'+say('Օդի որակի հաշվետվություն','Air quality report')+' · '+esc(selectedName())+'</h2><p>'+date(new Date().toISOString())+'</p>'
    +widget()+'<div id="report-map-slot"></div>'+pollutantPanel()+historyPanel()
    +(forecasts.length?'<section class="surface block"><h2>'+t('forecast')+' · Open-Meteo / CAMS</h2><div class="report-forecast">'
      +forecasts.map(row=>'<div '+tint(row.aqi)+'><b>'+format(row.at,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})+' · AQI '+num(row.aqi,0)+'</b><br>'+catLabel(row.aqi)+(issueText(row.aqi)?'<br>'+issueText(row.aqi):'')+'</div>').join('')+'</div></section>':'')
    +'<p class="source">'+source+' · '+cams+' · '+epa+' · '+who+'</p></div>';
  document.body.append(report);
  const container=report.querySelector('#report-map-slot');
  if(mapElement&&map&&mapElement.querySelector('.leaflet-tile-loaded')){
    const snapshot=mapElement.cloneNode(true);
    snapshot.removeAttribute('id');
    snapshot.className+=' map-snapshot';
    snapshot.style.width=mapElement.clientWidth+'px';
    snapshot.style.height=mapElement.clientHeight+'px';
    snapshot.setAttribute('inert','');
    snapshot.querySelectorAll('.leaflet-control-zoom').forEach(node=>node.remove());
    container.append(snapshot);
  }else if(state.selection){
    const snapshot=document.createElement('div');
    snapshot.className='map-snapshot report-coordinate';
    container.append(snapshot);
    const point=state.selection;
    const nearby=state.stations.filter(p=>distance(p,point)<=12).slice(0,50);
    coordinatePlot(snapshot,[{...point,aqi:r?.aqi,name:selectedName()},...nearby.map(p=>({...p,name:name(p),aqi:p.reading?.aqi}))],
      {label:p=>p.name,color:p=>category(p.aqi)?.[1]??'#aebec9',dots:p=>num(p.aqi,0),notice:say('Կոորդինատային պատկեր','Coordinate view'),detail:p=>p.name,bounds:{north:point.lat+.13,south:point.lat-.13,west:point.lon-.18,east:point.lon+.18}});
  }
  report.querySelectorAll('[id]').forEach(node=>node.removeAttribute('id'));
  report.onclick=event=>{
    const file=event.target.closest('[data-file]')?.dataset.file;
    if(file==='pdf')window.print();
    if(file==='close')report.close();
    if(file==='json')download('airmenia-report.json',JSON.stringify(payload,null,2),'application/json');
    if(file==='csv')download('airmenia-history.csv','\uFEFF'+csv(rows.map(row=>({...row,location:selectedName(),source:payload.historySource}))),'text/csv;charset=utf-8');
  };
  report.addEventListener('close',()=>report.remove(),{once:true});
  report.showModal();
}
const healthFields=['asthma','copd','cardiovascular','allergies','pregnancy','children','elderly'];
function account(route){
  const register=route==='register';
  const destination=location.hash.endsWith('?planner')?'planner':'dashboard';
  const profile=route==='profile';
  const existing=state.user?.healthProfile??{};
  const field=(key,type,extra='')=>'<label>'+t(key)+'<input type="'+type+'" name="'+key+'" '+extra+'></label>';
  main.innerHTML=lead(t(route),say('Հաշիվ և նախընտրություններ','Account and preferences'))
    +'<section class="panel wide" id="account-panel">'+(!data.available()?'<p class="notice">'+t('unavailableBackend')+'</p>':'')
    +(profile&&!state.user?link('login',t('login')):'<form id="account"><fieldset '+(!data.available()?'disabled':'')+'>'
    +(!profile?field('email','email','required autocomplete="email" maxlength="254"')+field('password','password','required autocomplete="'+(register?'new-password" minlength="8"':'current-password"')):'')
    +((register||profile)?'<fieldset class="health-questions"><legend>'+t('healthProfile')+'</legend><p class="source">'
        +say('Պատասխանները կամավոր են։ Պլանավորիչը «Այո» պատասխաններն օգտագործում է օդի աղտոտման նկատմամբ զգայունությունը հաշվի առնելու համար։',
          'Answers are optional. The planner uses Yes answers to account for sensitivity to air pollution.')+' <a href="#privacy">'+say('Գաղտնիություն','Privacy')+'</a></p>'
        +healthFields.map(key=>'<label>'+t(key)+'<select name="'+key+'"><option value="">'+say('Նախընտրում եմ չպատասխանել','Prefer not to answer')+'</option>'
          +'<option value="yes" '+(existing[key]===true?'selected':'')+'>'+say('Այո','Yes')+'</option>'
          +'<option value="no" '+(existing[key]===false?'selected':'')+'>'+say('Ոչ','No')+'</option></select></label>').join('')
        +'</fieldset>':'')
    +'<button class="primary" type="submit">'+t(profile?'save':route)+'</button></fieldset></form>')
    +status()+'<div class="actions">'+(route==='login'?link(destination==='planner'?'register?planner':'register',t('register')):route==='register'?link(destination==='planner'?'login?planner':'login',t('login')):'')+'</div></section>';
  const form=main.querySelector('#account');
  if(form)form.onsubmit=async event=>{
    event.preventDefault();
    const formData=new FormData(form);
    const payload={};
    const out=main.querySelector('#status');
    const button=form.querySelector('button');
    if(!profile)for(const key of ['email','password'])payload[key]=formData.get(key);
    if(register||profile)payload.healthProfile=Object.fromEntries(healthFields.flatMap(key=>{
      const value=formData.get(key);
      return value ? [[key,value==='yes']] : [];
    }));
    button.disabled=true;out.textContent=t('loading');
    try{
      const response=await data.send(profile?'/api/profile':'/api/auth/'+route,profile?'PATCH':'POST',payload);
      state.user=response.user??null;
      if(!out.isConnected)return;
      if(profile){clearPlan();out.textContent=say('Պահպանված է։','Saved.');return;}
      if(register&&!state.user)location.hash='login';
      else if(state.user)location.hash=destination;
      else out.textContent=t('failure');
    }catch(error){out.textContent=error.status===409?say('Այս էլ․ հասցեն արդեն գրանցված է։','This email is already registered.'):error.status===401?say('Էլ․ հասցեն կամ գաղտնաբառը սխալ է։','The email or password is incorrect.'):t('failure');}
    finally{button.disabled=false;}
  };
}

const pages={dashboard,map:dashboard,forecast:forecastPage,planner,information:about,privacy,
  login:()=>account('login'),register:()=>account('register'),profile:()=>account('profile')};
function refresh(){
  const route=page();
  const focused=document.activeElement;
  const search=main.querySelector('#place-search');
  const query=search?.value;
  const previousStrip=main.querySelector('.forecast-strip')?.scrollLeft??0;
  document.documentElement.lang=state.language;
  document.title='Airmenia · '+(route==='information'?say('Նախագծի մասին','About the project'):route==='privacy'?say('Գաղտնիություն','Privacy'):t(route));
  document.querySelector('.skip').textContent=t('skip');
  document.querySelector('#nav').setAttribute('aria-label',say('Հիմնական ընտրացանկ','Main navigation'));
  document.querySelector('#nav').innerHTML=[['dashboard',say('Գլխավոր','Home')],['information',say('Նախագծի մասին','About the project')],
    ['privacy',say('Գաղտնիություն','Privacy')]].map(([key,label])=>'<a href="#'+key+'" '+((route===key)?'aria-current="page"':'')+'>'+label+'</a>').join('');
  document.querySelector('#utilities').innerHTML=[['planner','plan',t('planner')]].map(([key,glyph,label])=>
    '<a class="icon-button" href="#'+key+'" title="'+label+'" aria-label="'+label+'">'+icon(glyph)+'</a>').join('')
    +'<button class="icon-button" id="export-report" title="'+say('Արտահանել հաշվետվություն','Export report')+'" aria-label="'+say('Արտահանել հաշվետվություն','Export report')+'" '+(state.selection?'':'disabled')+'>'+icon('export')+'</button>'
    +(state.user?link('profile',t('profile'))+'<button class="sign-out" id="logout">'+t('logout')+'</button>':link('login',t('login'))+link('register',t('register')))
    +'<button id="language" type="button" lang="'+(hy()?'en':'hy')+'">'+say('EN','Հայ')+'</button>';
  document.querySelector('#language').onclick=()=>{
    state.language=hy()?'en':'hy';
    localStorage.setItem('airmenia.language',state.language);
    lastMapCatalog=null;
    refresh();
    document.querySelector('#language').focus();
  };
  document.querySelector('#export-report').onclick=openReport;
  document.querySelector('#footer').innerHTML='<span>Airmenia · '+say('Օդի որակի մոնիթորինգ','Air quality monitoring')+'</span><span>'+source+' · '+cams+'</span>';
  mapElement?.remove();
  const currentForm=main.querySelector('#account');
  if(!currentForm||currentForm.dataset.view!==route+state.language+Boolean(state.user)){
    if(Object.hasOwn(pages,route))pages[route]();
  else if(route==='reports')dashboard();
  else main.innerHTML=lead('404',say('Էջը չի գտնվել։','Page not found.'))+link('dashboard',t('dashboard'));
  }
  const accountForm=main.querySelector('#account');
  if(accountForm)accountForm.dataset.view=route+state.language+Boolean(state.user);
  renderMap();
  bindSearch();
  const impactNote=main.querySelector('.forecast-impact-note');
  const impacts=main.querySelectorAll('[data-impact]');
  impacts.forEach(button=>{
    const show=()=>{
      impacts.forEach(item=>item.setAttribute('aria-pressed',String(item===button)));
      impactNote.textContent=button.dataset.impactHour+' · '+button.dataset.impact;
    };
    button.addEventListener('pointerenter',show);
    button.addEventListener('focus',show);
    button.addEventListener('click',show);
  });
  const newSearch=main.querySelector('#place-search');
  if(newSearch&&query){newSearch.value=query;if(focused===search)newSearch.dispatchEvent(new Event('input'));}
  if(focused?.id&&focused!==main&&focused!==document.body)document.getElementById(focused.id)?.focus({preventScroll:true});
  const strip=main.querySelector('.forecast-strip');
  if(strip)strip.scrollLeft=previousStrip;
  main.querySelectorAll('[data-locate]').forEach(button=>button.onclick=geolocate);
  main.querySelectorAll('[data-period]').forEach(button=>button.onclick=()=>{state.period=button.dataset.period;refresh();main.querySelector('[data-period="'+state.period+'"]')?.focus();});
  const metric=main.querySelector('#metric');
  if(metric)metric.onclick=()=>{state.metric=state.metric==='aqi'?'pm':'aqi';refresh();};
  const historical=selectedHistory().rows;
  const inspect=button=>{
    const row=historical[Number(button.dataset.historyIndex)];
    document.querySelector('#history-value').textContent=date(row.at)+' · '+num(state.metric==='aqi'?row.aqi:row.pm);
    main.querySelectorAll('[data-history-index]').forEach(item=>item.setAttribute('aria-pressed',String(item.dataset.historyIndex===button.dataset.historyIndex)));
  };
  main.querySelectorAll('[data-history-index]').forEach(button=>{button.onclick=()=>inspect(button);button.onfocus=()=>inspect(button);});
  main.querySelectorAll('[data-activity]').forEach(button=>button.onclick=()=>{state.activity=button.dataset.activity;clearPlan();refresh();main.querySelector('[data-activity="'+state.activity+'"]')?.focus();});
  const durationSelect=main.querySelector('#plan-duration');
  if(durationSelect)durationSelect.onchange=()=>{state.duration=Number(durationSelect.value);clearPlan();refresh();};
  const sensitive=main.querySelector('#sensitive');
  if(sensitive)sensitive.onchange=()=>{state.sensitive=sensitive.checked;clearPlan();refresh();};
  const logout=main.querySelector('#logout');
  if(logout)logout.onclick=async()=>{
    try{await data.send('/api/auth/logout','POST',{});state.user=null;state.sensitive=false;clearPlan();refresh();}
    catch{logout.insertAdjacentText('afterend',t('failure'));}
  };
  main.setAttribute('aria-busy','false');
}
document.querySelector('.skip').onclick=event=>{event.preventDefault();main.focus();};
window.addEventListener('hashchange',()=>{
  refresh();
  if(page()==='map')main.querySelector('.map-panel')?.scrollIntoView();
  else if(page()==='reports'&&state.selection)openReport();
  else window.scrollTo(0,0);
  main.focus({preventScroll:true});
});
catalogTask=loadCatalog();
refresh();
geolocate();
scheduleRefresh();
data.archive().then(archive=>{
  state.archive=archive;
  if(!state.catalogOnline&&Array.isArray(archive.stations)){
    state.stations=archive.stations.filter(row=>Number.isFinite(row.lat)&&Number.isFinite(row.lon))
      .map(row=>({id:String(row.id),hy:row.name,en:row.name,cityId:row.city,
        lat:row.lat,lon:row.lon,kind:'station',archiveReading:row}));
  }
  refresh();
}).catch(()=>{});
if(data.available())data.api('/api/auth/session').then(session=>{state.user=session?.user??null;refresh();}).catch(()=>{});
