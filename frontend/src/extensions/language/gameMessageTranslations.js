// 게임 시작·진행·종료 화면의 동적 문장 번역
// 게임 데이터, 좌표, 타이머, 사용자 입력은 변경하지 않는다.

export function translateGameMessage(text, parent) {
  // 사용자 닉네임 및 입력값은 변경하지 않는다.
  if (parent?.closest('input, textarea, .lb-name')) {
    return text;
  }

  // 게임 시작 안내
  if (parent?.closest('.pr-overlay')) {
    if (text.includes('서버 연결 중')) {
      return text.replace('서버 연결 중', 'Connecting to Server');
    }

    if (text.includes('달빛 사탕') && text.includes('부우를 피해 탈출하라')) {
      return text.replace(
        /달빛 사탕 (\d+)개(?:와 트릿하우스 (\d+)곳을 모두 완료하고|를\s*모아) 부우를 피해 탈출하라!/,
        (_, candies, houses) => houses
          ? `Collect ${candies} Moonlight Candies, complete ${houses} Treat Houses, and escape from Boo!`
          : `Collect ${candies} Moonlight Candies and escape from Boo!`
      );
    }

    if (text.includes('W/S 전진')) {
      return text
        .replace('W/S 전진·후진', 'W/S Forward/Backward')
        .replace('A/D 회전', 'A/D Turn')
        .replace('게임패드: 왼쪽 스틱 · 방향키', 'Gamepad: Left Stick / D-pad')
        .replace('부우에게 3번 잡히면 끝', 'Game Over after 3 captures by Boo');
    }

    // 클리어 안내: 전체 문장을 번역하여 한영 혼용 방지
    if (text.includes('모두 모았다!') && text.includes('할로윈 대작전 성공!')) {
      return text.replace(
        /(?:달빛 사탕|Moonlight Candies) (\d+)개를 모두 모았다! 펌킨의 할로윈 대작전 성공!/,
        (_, count) =>
          `All ${count} Moonlight Candies Collected! Pumpkin's Halloween Mission Complete!`
      );
    }

    if (text.includes('부우:')) {
      return text.replace(
        '부우: “축제 시작 전에는 사탕 금지야!”',
        'Boo: "No candy before the festival begins!"'
      );
    }

    if (text.includes('달빛 사탕')) {
      return text
        .replace(/달빛 사탕 (\d+)\/(\d+)/, 'Moonlight Candies $1/$2');
    }

    if (text.includes('기록 ')) {
      return text.replace(/^기록 /, 'Record ');
    }
  }

  // 사탕 수집 완료 → 탈출 구역 안내
  if (
    text.includes('사탕을 모두 모았다!') &&
    text.includes('탈출존으로 이동하자')
  ) {
    return text.replace(
      '사탕을 모두 모았다! 탈출존으로 이동하자',
      'All Candies Collected! Head to the Escape Zone!'
    );
  }

  return text;
}
