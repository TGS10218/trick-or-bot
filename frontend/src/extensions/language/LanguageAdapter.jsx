import React from 'react';
import { useLanguage } from './languageStore.js';
import { translateText } from './translations.js';

export default function LanguageAdapter({ children }) {
  const language = useLanguage();

  return (
    <div lang={language} data-game-language={language}>
      {children}
    </div>
  );
}

export function TranslatedText({ text }) {
  const language = useLanguage();

  return <>{translateText(text, language)}</>;
}
