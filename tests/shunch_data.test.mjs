import test from 'node:test';
import assert from 'node:assert/strict';
globalThis.document = {querySelector: () => null};
const data = await import('../frontend/js/data.js');

test('forecast requests deduplicate, separate providers and retry failed responses', async t => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(new URL(url));
    return new Response('{"hourly":{}}', {status:calls.length === 1 ? 503 : 200});
  });
  await assert.rejects(data.air(40,44), {status:503});
  await Promise.all([data.air(40,44),data.air(40,44),data.weather(40,44)]);
  assert.equal(calls.length,3);
  assert.equal(calls[1].pathname,'/v1/air-quality');
  assert.equal(calls[2].pathname,'/v1/forecast');
  assert.equal(calls[2].searchParams.get('timeformat'),'unixtime');
  await data.air(41,44);
  assert.equal(calls.length,4);
});

