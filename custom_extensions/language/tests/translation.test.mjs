import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

async function loadModule(path) {
  const code = await readFile(new URL(path, import.meta.url), 'utf8');
  return import(`data:text/javascript;charset=utf-8,${encodeURIComponent(code)}`);
}

const { translateText } = await loadModule(
  '../../../frontend/src/extensions/language/translations.js'
);

const { translateExtraText } = await loadModule(
  '../extraTranslations.js'
);

test('UT-01: 한국어를 영어로 번역', () => {
  assert.equal(translateText('언어 설정', 'en'), 'Language Settings');
});

test('UT-02: 한국어 설정에서는 원문 유지', () => {
  assert.equal(translateText('언어 설정', 'ko'), '언어 설정');
});

test('UT-03: 번역 목록에 없는 문구는 원문 유지', () => {
  assert.equal(translateText('없는 문구', 'en'), '없는 문구');
});

test('UT-04: 게임 진행 메시지 번역', () => {
  assert.equal(
    translateExtraText('문이 열렸다! 안으로 들어가자'),
    "The Door Is Open! Let's Go Inside!"
  );
});

test('UT-05: 동적 사탕 개수 번역', () => {
  assert.equal(
    translateExtraText('Moonlight Candies 3개를 모두 모았다! 펌킨의 할로윈 대작전 성공!'),
    "Collected All 3 Moonlight Candies! Pumpkin's Halloween Mission Complete!"
  );
});

test('UT-06: 레벨 안내 문구 번역', () => {
  assert.equal(
    translateExtraText('달빛 사탕 3개와 트릿하우스 2곳을 모두 완료하고 부우를 피해 탈출하라!'),
    'Collect 3 Moonlight Candies, complete 2 Treat House, and escape from Boo!'
  );
});

test('UT-07: 숫자 입력은 그대로 반환', () => {
  assert.equal(translateExtraText(123), 123);
});
