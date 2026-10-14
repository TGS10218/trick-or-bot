import { getLanguage } from './language.js';
import { translateText } from './translations.js';
import { translateGameMessage } from './gameMessageTranslations.js';
import { translateDynamicText } from './dynamicTranslations.js';

const originals = new WeakMap();

const SKIP_SELECTOR = [
  'script',
  'style',
  'textarea',
  'option',
  '.admin-topbar',
  '.rc-login-screen',
  '.rc-login-card',
  '.rc-relogin',
].join(',');

function isAdminScreen() {
  return Boolean(
    document.querySelector('.admin-topbar') ||
    document.querySelector('.rc-login-screen') ||
    document.querySelector('.rc-relogin') ||
    document.querySelector('.rc-admin')
  );
}

function translateVisibleText(text, parent) {
  const translated = translateText(text, 'en');

  if (translated !== text) {
    return translated;
  }

  // 시간처럼 값이 동적으로 바뀌는 문구
  if (text.startsWith('제한 시간 ')) {
    return text.replace(/^제한 시간 /, 'Time Limit ');
  }

  if (text.startsWith('달빛 사탕 ')) {
    return text.replace(/^달빛 사탕 /, 'Moonlight Candies ');
  }

  if (text.startsWith('기록 ')) {
    return text.replace(/^기록 /, 'Record ');
  }

  const gameTranslated = translateGameMessage(text, parent);

  if (gameTranslated !== text) {
    return gameTranslated;
  }

  return translateDynamicText(text, parent);
}

function updateTextNode(node, language) {
  const parent = node.parentElement;

  if (!parent || parent.closest(SKIP_SELECTOR)) {
    return;
  }

  const current = node.nodeValue;
  const remembered = originals.get(node);

  // React가 문구를 다시 쓴 경우 원본 갱신
  if (
    remembered === undefined ||
    (
      current !== remembered.original &&
      current !== remembered.translated
    )
  ) {
    originals.set(node, {
      original: current,
      translated: null,
    });
  }

  const record = originals.get(node);

  const next = language === 'en'
    ? translateVisibleText(record.original, parent)
    : record.original;

  record.translated = next;

  if (current !== next) {
    node.nodeValue = next;
  }
}

function applyTranslations() {
  // 관리자 관련 화면에서는 번역 처리 금지
  if (isAdminScreen()) {
    return;
  }

  const root = document.getElementById('root');

  if (!root) {
    return;
  }

  const language = getLanguage();

  const walker = document.createTreeWalker(
    root,
    NodeFilter.SHOW_TEXT
  );

  const nodes = [];

  while (walker.nextNode()) {
    nodes.push(walker.currentNode);
  }

  for (const node of nodes) {
    updateTextNode(node, language);
  }
}

let scheduled = false;

function scheduleTranslation() {
  if (scheduled) return;

  scheduled = true;

  setTimeout(() => {
    scheduled = false;
    applyTranslations();
  }, 100);
}

const observer = new MutationObserver(scheduleTranslation);

function start() {
  const root = document.getElementById('root');

  if (!root) {
    setTimeout(start, 100);
    return;
  }

  observer.observe(root, {
    childList: true,
    characterData: true,
    subtree: true,
  });

  window.addEventListener(
    'trick-or-bot-language-change',
    scheduleTranslation
  );

  window.addEventListener('storage', scheduleTranslation);

  applyTranslations();
}

start();
