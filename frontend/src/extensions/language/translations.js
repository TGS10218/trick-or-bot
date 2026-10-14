export const translations = {
  '설정': 'Settings',
  '언어': 'Language',
  '언어 설정': 'Language Settings',
  '사운드': 'Sound',
  '사운드 설정': 'Sound Settings',
  '그래픽': 'Graphics',
  '그래픽 설정': 'Graphics Settings',

  '텍스트 언어': 'Text Language',
  '음성 언어': 'Voice Language',
  '한국어': 'Korean',

  '마스터 볼륨': 'Master Volume',
  '배경음': 'Background Music',
  '보이스': 'Voice',
  '효과음': 'Sound Effects',
  '다이내믹 레인지': 'Dynamic Range',
  '기본값': 'Default',
  '야간 모드': 'Night Mode',
  '강한 압축': 'Strong Compression',

  '그래픽 품질': 'Graphics Quality',
  '해상도': 'Resolution',
  '프레임 레이트': 'Frame Rate',
  '음영 품질': 'Shadow Quality',
  '반사 품질': 'Reflection Quality',
  '캐릭터 품질': 'Character Quality',
  '필드 세부 사항': 'Environment Detail',
  '이펙트 품질': 'Effects Quality',
  '광원 효과': 'Lighting Effects',
  '높음': 'High',
  '중간': 'Medium',
  '낮음': 'Low',

  '레벨을 선택하세요': 'Select a Level',
  '제한 시간': 'Time Limit',
  '준비 중': 'Preparing',
  '● 선택됨': '● Selected',
  '○ 선택 가능': '○ Available',
  '선택한 레벨': 'Selected Level',
  '게임 시작 →': 'Start Game →',

  '첫 번째 밤': 'The First Night',
  '둘레길': 'The Trail',
  '멈춰 보기': 'Stop and Look',
  '예측 불가': 'Unpredictable',
  '최후의 밤': 'The Final Night',

  '추적': 'Chase',
  '추적중': 'Chasing',
  '수색': 'Searching',
  '수색 중': 'Searching',
  '순찰(해제)': 'Patrol (Reset)',
  '의심 30%': 'Suspicion 30%',
  '의심 70%': 'Suspicion 70%',
  '피격': 'Hit',
  '두근두근': 'Heartbeat',
  '조용함': 'Quiet',
  '들켰다!': 'Detected!',
  '발각!': 'Discovered!',
  '부우가 쫓아온다!': 'Boo is chasing you!',
  '부우가 수상하게 여긴다': 'Boo is suspicious!',

  '재시작': 'Restart',
  '잡혔다!': 'Caught!',
  '달빛 사탕': 'Moonlight Candies',
  '기록': 'Record',
  '기록 저장': 'Save Record',
  '닉네임 (최대 12자)': 'Nickname (max 12 characters)',

  '불러오는 중…': 'Loading...',
  '아직 기록이 없습니다.': 'No records yet.',
  '내 기록은 10위밖입니다.': 'Your record is outside the top 10.',
  '기록은 클리어 시간 기준 빠른 순': 'Ranked by fastest clear time',
  '레벨 선택으로 →': 'Back to Level Select →',
  ' (나)': ' (Me)',

  'HUD 미리보기 (mock)': 'HUD Preview (Mock)',
  '모의 감지': 'Mock Detection',
  '모의 입력 · 실제 웹캠/부우 추적 미연결':
    'Mock input · Real webcam/Boo tracking disconnected',

  '일시정지': 'Paused',
  '게임이 재개되면 이어서 진행합니다.':
    'The game will continue when resumed.',
  '으앗, 벽이다! 다른 길로 도망가자 👻':
    'Watch out, a wall! Find another way! 👻',
};

export function translateText(text, language = 'ko') {
  if (language !== 'en') return text;
  return translations[text] ?? additionalTranslations[text] ?? text;
}

// 추가 게임 안내 문구
export const additionalTranslations = {
  '게임 서버 확인중…': 'Checking game server...',
  '게임 서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인하세요.':
    'Cannot connect to the game server. Check that the backend is running.',
  '게임은 3초 후 시작됩니다. W 전진, A 좌회전, D 우회전.':
    'The game starts in 3 seconds. W: Forward, A: Turn Left, D: Turn Right.',

  '게임 시작': 'Start Game',
  '서버 연결 중…': 'Connecting to server...',
  '레벨 선택으로': 'Back to Level Select',

  '관전 모드': 'Spectator Mode',
  '관전 중': 'Spectating',
  '직접 플레이하러 가기': 'Go to Player Mode',

  '모의 입력을 적용하지 못했습니다.': 'Failed to apply mock input.',
  '부우의 눈': "Boo's Eye",
  '카메라 연결 중…': 'Connecting to camera...',
  'CCTV 감지': 'CCTV Detection',

  '달빛 사탕을 모두 모았다!': 'All Moonlight Candies Collected!',
  '탈출존으로 이동하자': 'Head to the Escape Zone!',
  '펌킨의 할로윈 대작전 성공!':
    "Pumpkin's Halloween Mission Complete!",

  '닉네임': 'Nickname',
  '저장 실패': 'Save Failed',
  '게임 종료': 'Game Over',
  '게임 준비 중': 'Preparing Game',
};
