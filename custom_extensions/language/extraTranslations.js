// Trick or Bot 추가 영어 번역
// 기존 프로젝트 및 기존 번역 파일은 수정하지 않는다.

export function translateExtraText(text) {
  if (typeof text !== 'string') return text;

  const translations = {
    // 설정 - 소리
    '대사': 'Dialogue',
    '음소거': 'Mute',
    '게임 중 끄기': 'Mute During Gameplay',
    '꺼짐': 'Off',

    // 게임 진행
    '탈출할 준비가 됐다! 탈출존으로 이동하자':
      'Ready to Escape! Head to the Exit Zone!',
    '문이 열렸다! 안으로 들어가자':
      "The Door Is Open! Let's Go Inside!",

    // 게임 종료
    '펌킨의 할로윈 대작전 성공!':
      "Pumpkin's Halloween Mission Complete!",
    '닉네임 (최대 12자)': 'Nickname (Max 12 Characters)',

    // 오류 메시지
    '시작할 수 없음': 'Unable to Start',
    '공통 설정이 변경되었습니다':
      'Shared Settings Have Changed',
    '게임 서버를 재시작하세요':
      'Please Restart the Game Server',
  };

  const original = text.trim();

  if (translations[original]) {
    return translations[original];
  }

  // 사탕 개수에 따라 달라지는 게임 종료 메시지
  const candyMatch = original.match(
    /^Moonlight Candies\s*(\d+)개를 모두 모았다!\s*펌킨의 할로윈 대작전 성공!$/
  );

  if (candyMatch) {
    return `Collected All ${candyMatch[1]} Moonlight Candies! Pumpkin's Halloween Mission Complete!`;
  }

  // 레벨 안내 문구
  const levelMatch = original.match(
    /달빛 사탕\s*(\d+)개와\s*트릿하우스\s*(\d+)곳을 모두 완료하고 부우를 피해 탈출하라!/
  );

  if (levelMatch) {
    return `Collect ${levelMatch[1]} Moonlight Candies, complete ${levelMatch[2]} Treat House, and escape from Boo!`;
  }

  return text;
}
