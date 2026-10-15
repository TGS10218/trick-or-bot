// Original supplied PNGs live in public, so the same URLs work in Vite and dist.
const asset = (name) => `/assets/ui/ready-cards/${name}`;

// Native PNG coordinates map into the same 3:4 artboard as object-fit: contain.
// The replacement ghost frame is 1084 × 1451; include its small letterbox so
// its illustration and copy stay aligned without resizing the original file.
const rect = (x, y, width, height, canvasWidth = 1086, canvasHeight = 1448) => {
  const fit = Math.min(1086 / canvasWidth, 1448 / canvasHeight);
  return { x: (x * fit + (1086 - canvasWidth * fit) / 2) / 1086,
    y: (y * fit + (1448 - canvasHeight * fit) / 2) / 1448,
    width: width * fit / 1086, height: height * fit / 1448 };
};
export const READY_CARD_FRAMES = {
  left: {
    frontFrameSrc: asset('cardframe1.png'), backSrc: asset('left_card_back_common.png'),
    illustrationArea: rect(170, 215, 746, 615), textArea: rect(170, 940, 746, 280),
    frontAlignment: { scale: 1320 / 1325, y: 5.384906 / 1448 },
    backAlignment: { scale: 1320 / 1321, y: -.5 / 1448 },
  },
  right: {
    frontFrameSrc: asset('cardframe2.png'), backSrc: asset('right_card_back_common.png'),
    illustrationArea: rect(205, 245, 674, 600, 1084, 1451), textArea: rect(200, 960, 684, 260, 1084, 1451),
    frontAlignment: { scale: 1320 / (1314 * 1448 / 1451), y: 1.621005 / 1448 },
    backAlignment: { scale: 1320 / 1311, y: -4.5 / 1448 },
  },
};

const card = (level, side, title, body, illustrationAlt, effect = 'float', note = '') => ({
  id: `lv${level}-${side}`, level, side, title, body, note, illustrationAlt, effect,
  illustrationSrc: asset(`lv${level}_card${side === 'left' ? 1 : 2}.png`),
  illustrationPosition: '50% 50%',
});

// Lv3 / Lv5 copy follows the user's approved corrections after the rule audit.
// Other draft differences are documented in README rather than silently edited.
export const READY_CARD_CONTENT = {
  1: [
    card(1, 'left', '미니맵을 살펴봐!', '사탕과 아이템은 어디 있을까?\n부우도 가까이 오면 미니맵에 보여!', '사탕과 부우, 모래시계가 표시된 미니맵'),
    card(1, 'right', '사탕 세 개, 탈출 준비!', '부우의 눈을 피해 사탕 3개를 모아봐!\n모두 모으면 탈출문이 활짝!', '사탕을 모으며 빛나는 탈출문으로 향하는 펌킨'),
  ],
  2: [
    card(2, 'left', '파수꾼의 눈을 피해!', '감시존에서 들키면 부우가 네 위치를 알아채!\n파수꾼의 눈을 피해 움직여봐.', '파수꾼의 붉은 감시 범위 뒤에 숨은 펌킨과 부우', 'glow'),
    card(2, 'right', '트릭 오어 트릿!', '패드에서 ‘트릭 오어 트릿!’ 세 번!\n불 3개를 모두 켜야 탈출할 수 있어.', '트릿하우스 패드에 서서 전구를 밝히는 펌킨', 'float', '패드에 서 있으면 자동으로 진행돼요.'),
  ],
  3: [
    card(3, 'left', '시간아, 잠깐만!', '모래시계를 챙기고 [1] 키를 눌러봐!\n제한시간도, 부우도 잠깐 쉬어 가!', '모래시계를 사용하는 펌킨과 파수꾼을 그린 설명용 장면', 'glow'),
    card(3, 'right', '더 꼼꼼해진 부우!', '부우의 탐색이 더 꼼꼼해졌어!\n파수꾼도 하나 더 늘었으니 조심조심!', '두 파수꾼의 감시 범위와 부우의 탐색 경로', 'glow'),
  ],
  4: [
    card(4, 'left', '스르륵, 투명 펌킨!', '[2] 키를 눌러 투명망토로 모습을 숨겨봐!\n보이지 않는 틈을 타 사탕을 모으자.', '마법 망토를 두르고 부우 옆에서 사탕을 모으는 펌킨', 'magic'),
    card(4, 'right', '똑똑! 들를 집이 또 있어!', '이번엔 트릿하우스가 하나 더!\n집집마다 불을 밝히고 탈출하자.', '두 트릿하우스 사이를 이동하는 펌킨'),
  ],
  5: [
    card(5, 'left', '틈틈이, 부우 출동!', '부우가 주기적으로 네 위치를 알고 달려와!\n잡히기 전에 잽싸게 피하자!', '시계 앞에서 펌킨을 빠르게 쫓는 부우', 'glow'),
    card(5, 'right', '마지막 밤, 파티가 기다려!', '드디어 마지막 도전이야!\n얼른 탈출하고 할로윈 파티를 시작하자!', '할로윈 파티에서 사탕 바구니를 든 펌킨과 부우'),
  ],
};

export function readyCardAssets(level) {
  if (!READY_CARD_CONTENT[level]) return [];
  return [...Object.values(READY_CARD_FRAMES).flatMap(({ frontFrameSrc, backSrc }) => [frontFrameSrc, backSrc]),
    ...READY_CARD_CONTENT[level].map(({ illustrationSrc }) => illustrationSrc)];
}

// Fire-and-forget prefetch; never waits for an image before allowing play.
export function preloadReadyCards(level) {
  if (typeof Image === 'undefined') return;
  for (const src of readyCardAssets(level)) { const image = new Image(); image.src = src; }
}
