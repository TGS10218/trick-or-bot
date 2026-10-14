// Trick or Bot 게임 화면 전용 동적 번역
// 관리자 화면 및 게임 상태값은 변경하지 않는다.

const exactTexts = new Map([
  ['🗺 쿼터뷰', 'Quarter View'],
  ['🎥 카메라', 'Camera'],
  ['쿼터뷰', 'Quarter View'],
  ['카메라', 'Camera'],
  ['펌킨 카메라 연결 중…', 'Connecting to Pumpkin Camera…'],
  ['부우 카메라 연결 중…', 'Connecting to Boo Camera…'],
  ['REC · 부우의 눈', "REC · Boo's Eye"],
  ['V 키로도 바꿀 수 있어요', 'You can also press V to switch views.'],
  ['👀 관전 중 · 조작할 수 없어요', '👀 Spectating · Controls disabled'],

  [
    '할로윈 밤, 꼬마 펌킨이 사탕 단속 유령 부우를 피해 달빛 사탕 세 개를 모으고, 축제 종이 울리기 전에 비밀 사탕 축제로 탈출하세요!!',
    'On Halloween night, help little Pumpkin collect three Moonlight Candies while avoiding Boo, the candy-patrol ghost, and escape to the secret candy festival before the bell rings!'
  ],
]);

const debugTerms = [
  ['입력 RTT', 'Input RTT'],
  ['영상', 'Video'],
  ['게임', 'Game'],
  ['처리', 'Processing'],
  ['지연', 'Latency'],
  ['상태', 'State'],
  ['펌킨', 'Pumpkin'],
  ['부우', 'Boo'],
  ['획득', 'Collected'],
  ['판정', 'Detection'],
  ['수신', 'Received'],
  ['사라짐', 'Disappeared'],
  ['연결중', 'Connecting'],
];

export function translateDynamicText(text, parent) {
  const trimmed = text.trim();

  if (exactTexts.has(trimmed)) {
    const leading = text.match(/^\s*/)?.[0] ?? '';
    const trailing = text.match(/\s*$/)?.[0] ?? '';

    return leading + exactTexts.get(trimmed) + trailing;
  }

  // 쿼터뷰/카메라 버튼
  if (parent?.closest('.pr-view')) {
    return text
      .replace('쿼터뷰', 'Quarter View')
      .replace('카메라', 'Camera');
  }

  // 카메라 연결 안내
  if (parent?.closest('.pr-cam-wait, .pr-boocam')) {
    return text
      .replace('펌킨', 'Pumpkin')
      .replace('부우', 'Boo')
      .replace('카메라 연결 중', 'Camera Connecting')
      .replace('부우의 눈', "Boo's Eye");
  }

  // 게임 디버그 정보: 숫자와 좌표는 변경하지 않음
  if (parent?.closest('.pr-debug')) {
    let result = text;

    for (const [ko, en] of debugTerms) {
      result = result.replaceAll(ko, en);
    }

    return result;
  }

  // 부우 얼리기: 남은 초는 유지
  if (parent?.closest('.pr-freeze')) {
    return text
      .replace('부우 · 타이머 정지', 'Boo · Timer Frozen')
      .replace(/(\d+)초/, '$1s');
  }

  return text;
}
