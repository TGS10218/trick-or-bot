import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { getLanguage, setLanguage } from './language.js';

function LanguagePicker() {
  const [language, setCurrentLanguage] = useState(getLanguage);
  const [position, setPosition] = useState(null);

  useEffect(() => {
    function update() {
      // 관리자 화면에서는 표시하지 않음
      if (document.querySelector('.rc-login-screen')) {
        setPosition(null);
        return;
      }

      const selectedTab = document.querySelector(
        '.settings-tabs button.selected'
      );

      const languageTab = selectedTab &&
        /언어|Language/i.test(selectedTab.textContent);

      const firstRow = document.querySelector(
        '.settings-content .settings-row'
      );

      const label = firstRow?.querySelector('span');
      const value = firstRow?.querySelector('.settings-value');

      if (
        !languageTab ||
        !/텍스트 언어|Text Language/i.test(label?.textContent ?? '') ||
        !value
      ) {
        setPosition(null);
        return;
      }

      const rect = value.getBoundingClientRect();

      setPosition(previous => {
        const next = {
          top: rect.top,
          left: rect.left,
          width: rect.width,
          height: rect.height,
        };

        if (
          previous &&
          Object.keys(next).every(k => previous[k] === next[k])
        ) {
          return previous;
        }

        return next;
      });
    }

    const syncLanguage = () => {
      setCurrentLanguage(getLanguage());
    };

    const timer = setInterval(update, 250);

    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    window.addEventListener(
      'trick-or-bot-language-change',
      syncLanguage
    );

    update();

    return () => {
      clearInterval(timer);
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
      window.removeEventListener(
        'trick-or-bot-language-change',
        syncLanguage
      );
    };
  }, []);

  if (!position) return null;

  return (
    <select
      aria-label={language === 'en' ? 'Text Language' : '텍스트 언어'}
      value={language}
      onChange={event => {
        const next = setLanguage(event.target.value);
        setCurrentLanguage(next);
      }}
      style={{
        position: 'fixed',
        top: position.top,
        left: position.left,
        width: position.width,
        height: position.height,
        zIndex: 10000,
        background: '#272031',
        color: '#ffffff',
        border: '1px solid #8e719c',
        borderRadius: 6,
        font: 'inherit',
        cursor: 'pointer',
      }}
    >
      <option value="ko">한국어</option>
      <option value="en">English</option>
    </select>
  );
}

function mountLanguagePicker() {
  if (document.getElementById('tob-language-picker-root')) return;

  const container = document.createElement('div');
  container.id = 'tob-language-picker-root';

  document.body.appendChild(container);
  createRoot(container).render(<LanguagePicker />);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', mountLanguagePicker, {
    once: true,
  });
} else {
  mountLanguagePicker();
}
