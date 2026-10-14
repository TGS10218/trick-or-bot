const STORAGE_KEY = 'trick-or-bot-language';

export function getLanguage() {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : 'ko';
  } catch {
    return 'ko';
  }
}

export function setLanguage(language) {
  const next = language === 'en' ? 'en' : 'ko';

  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // 저장소를 사용할 수 없어도 화면 선택은 허용
  }

  document.documentElement.lang = next;
  window.dispatchEvent(new CustomEvent('trick-or-bot-language-change', {
    detail: next,
  }));

  return next;
}

export const translations = {
  ko: {
    title: '언어 설정',
    textLanguage: '텍스트 언어',
    korean: '한국어',
    english: '영어',
    saved: '선택한 언어가 적용되었습니다.',
  },
  en: {
    title: 'Language Settings',
    textLanguage: 'Text Language',
    korean: 'Korean',
    english: 'English',
    saved: 'Your language preference has been applied.',
  },
};

export function translate(key, language = getLanguage()) {
  return translations[language]?.[key] ?? key;
}
