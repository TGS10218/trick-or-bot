import { useSyncExternalStore } from 'react';

import {
  getLanguage,
  setLanguage,
} from './language.js';

const EVENT_NAME = 'trick-or-bot-language-change';

export function subscribeLanguage(callback) {
  const onStorage = (event) => {
    if (event.key === 'trick-or-bot-language') {
      callback();
    }
  };

  window.addEventListener(EVENT_NAME, callback);
  window.addEventListener('storage', onStorage);

  return () => {
    window.removeEventListener(EVENT_NAME, callback);
    window.removeEventListener('storage', onStorage);
  };
}

export function useLanguage() {
  return useSyncExternalStore(
    subscribeLanguage,
    getLanguage,
    () => 'ko'
  );
}

export function changeLanguage(language) {
  return setLanguage(language);
}
