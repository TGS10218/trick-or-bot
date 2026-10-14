import { translateExtraText } from '/__tob_extra/extraTranslations.js';

const originals = new WeakMap();

const extraRules = [
  [/달빛 사탕\s*(\d+)\/(\d+)/g, 'Moonlight Candies $1/$2'],
  [/레벨 선택으로/g, 'Back to Level Select'],
  [/탈출할 준비가 됐다!\s*탈출존으로 이동하자/g,
    'Ready to Escape! Head to the Exit Zone!'],
  [/문이 열렸다!\s*안으로 들어가자/g,
    "The Door Is Open! Let's Go Inside!"],
  [/달빛 사탕\s*(\d+)\/(\d+)/g, 'Moonlight Candies $1/$2'],
];

function translate(text) {
  let result = translateExtraText(text);

  // 설정 > 소리: 기존 한국어 문구 번역
  result = result
    .replace(/게임\s*중\s*M\s*키/g, 'M Key During Gameplay')
    .replace(/게임\s*중\s*끄기/g, 'Mute During Gameplay')
    .replace(/음소거/g, 'Mute')
    .replace(/꺼짐/g, 'Off')
    .replace(/켜짐/g, 'On')
    .replace(/대사/g, 'Dialogue');

  for (const [pattern, replacement] of extraRules) {
    result = result.replace(pattern, replacement);
  }

  return result;
}

function isAdmin() {
  return Boolean(document.querySelector(
    '.admin-topbar, .rc-login-screen, .rc-relogin, .rc-admin'
  ));
}

function getLanguage() {
  try {
    return localStorage.getItem('trick-or-bot-language') === 'en'
      ? 'en'
      : 'ko';
  } catch {
    return 'ko';
  }
}

function update() {
  const root = document.getElementById('root');
  if (!root || isAdmin()) return;

  const english = getLanguage() === 'en';
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);

  while (walker.nextNode()) {
    const node = walker.currentNode;
    const parent = node.parentElement;

    if (!parent || parent.closest(
      'script, style, textarea, option, input, .admin-topbar'
    )) continue;

    const current = node.nodeValue;
    const previous = originals.get(node);

    if (previous && current !== previous.translated &&
        current !== previous.original) {
      originals.delete(node);
    }

    if (!english) {
      const record = originals.get(node);
      if (record && current === record.translated) {
        node.nodeValue = record.original;
      }
      originals.delete(node);
      continue;
    }

    if (!/[\uac00-\ud7a3]/.test(current)) continue;

    const result = translate(current);

    if (result !== current) {
      originals.set(node, {
        original: current,
        translated: result,
      });
      node.nodeValue = result;
    }
  }

  if (english) {
    for (const input of root.querySelectorAll('input[placeholder]')) {
      const current = input.getAttribute('placeholder');
      if (/[\uac00-\ud7a3]/.test(current)) {
        const translated = translate(current);
        if (translated !== current) {
          input.setAttribute('placeholder', translated);
        }
      }
    }
  }
}

let pending = false;

function schedule() {
  if (pending) return;
  pending = true;

  setTimeout(() => {
    pending = false;
    update();
  }, 180);
}

const observer = new MutationObserver(schedule);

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

  window.addEventListener('trick-or-bot-language-change', schedule);
  window.addEventListener('storage', schedule);

  schedule();
}

start();
