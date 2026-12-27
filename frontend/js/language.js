export function readLanguage(storage = window.localStorage) {
  const current = storage.getItem('shunch.language');
  const legacy = storage.getItem('airmenia.language');
  if (legacy !== null) {
    if (current === null) storage.setItem('shunch.language', legacy);
    storage.removeItem('airmenia.language');
  }
  return (current ?? legacy) === 'en' ? 'en' : 'hy';
}
