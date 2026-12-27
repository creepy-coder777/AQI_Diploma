import test from 'node:test';
import assert from 'node:assert/strict';
import {catalog, locate, observed, modeled, historyRows, forecastRows, plan} from '../frontend/js/monitor.js';

test('provider AQI and measurement timestamp survive normalization', () => {
  const at = '2026-12-06T20:58:00+04:00';
  const item = observed({aqi:101, measurement_time:at, 'pm2.5':35.7, pm10:56, no2:12, 'who_daily_pm2.5':24.3});
  assert.equal(item.aqi,101);
  assert.equal(item.at,at);
  assert.equal(item.candidate,'PM2.5');
  assert.equal(item.pm,24.3);
  assert.equal(item.pollutants.find(row=>row.key==='nitrogen_dioxide').unit,'ppb');
  assert.equal(observed({aqi:72,status:'offline'}).aqi,null);
});

test('null readings and CAMS stay distinguishable from observed AQI', () => {
  assert.equal(observed({'pm2.5':24.3}).aqi,null);
  const item = modeled({time:1796562000,us_aqi:0,us_aqi_pm2_5:0,pm2_5:0});
  assert.equal(item.aqi,0);
  assert.equal(item.source,'modeled');
  assert.equal(item.dominant,'PM2.5');
});

test('location selects a real nearby station or leaves the coordinates unassigned', () => {
  const places = catalog({regions:[],stations:[{id:1,title:'Station',latitude:40.18,longitude:44.51,aqi:103}]});
  assert.equal(locate({lat:40.18,lon:44.52},places.regions,places.stations).reference.id,'1');
  assert.equal(locate({lat:39,lon:46},places.regions,places.stations).reference,null);
});

test('weekly aggregation uses Armenian local dates and ignores absent measurements', () => {
  const points=[
    {timestamp:'2026-11-29T18:00:00Z',aqi:30},
    {timestamp:'2026-11-29T20:00:00Z',aqi:60},
    {timestamp:'2026-12-01T20:00:00Z',aqi:null},
    {timestamp:'2026-12-02T20:00:00Z',aqi:100}
  ];
  const result=historyRows({'30d':points},'week');
  assert.deepEqual(result.rows.map(row=>row.aqi),[30,80]);
  assert.equal(result.rows[1].at,'2026-11-30T00:00:00+04:00');
  const fallback=historyRows(null,'hour',[['2026-11-26T18:00:00+04:00',24.3,72]]);
  assert.equal(fallback.archived,true);
  assert.equal(fallback.rows[0].aqi,72);
});

test('weather joins forecast by time and missing factors do not become zero', () => {
  const time=1796562000;
  const air={hourly:{time:[time,time+3600],us_aqi:[45,165]}};
  const weather={hourly:{time:[time+3600],temperature_2m:[6],precipitation_probability:[25],wind_speed_10m:[40]}};
  const rows=forecastRows(air,weather,time*1000);
  assert.equal(rows[0].temp,undefined);
  assert.equal(plan(rows[0],'walk',false).weatherKnown,false);
  assert.equal(rows[1].temp,6);
  assert.equal(plan(rows[1],'cycle',true).level,2);
});
