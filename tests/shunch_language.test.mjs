import test from 'node:test';
import assert from 'node:assert/strict';
import {readLanguage} from '../frontend/js/language.js';

test('language upgrade preserves the current preference and is repeatable', () => {
  for (const current of [null, 'hy']) {
    const values = new Map([['airmenia.language', 'en']]);
    if (current) values.set('shunch.language', current);
    const storage = {
      getItem: key => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
      removeItem: key => values.delete(key)
    };
    assert.equal(readLanguage(storage), current ?? 'en');
    assert.equal(values.has('airmenia.language'), false);
    assert.equal(readLanguage(storage), current ?? 'en');
  }
});
