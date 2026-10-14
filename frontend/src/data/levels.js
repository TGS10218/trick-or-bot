// 화면 안내 문구. 실제 이름·제한 시간·시작 가능 여부는 /api/levels에서 받는다.
export const levels = [
  { id: 1, name: '첫 번째 밤', description: '달빛 사탕 3개를 모아 탈출해요.',
    tip: '부우의 순찰을 피해 길을 익혀요.', features: '사탕 수집' },
  { id: 2, name: '둘레길', description: '트릿하우스에서 주문을 완성해요.',
    tip: '발판에서 4초간 머물면 완료!', features: '트릿존 · CCTV' },
  { id: 3, name: '멈춰 보기', description: '멈춰 둘러보는 부우의 시야를 피해요.',
    tip: '모래시계로 부우와 시간을 멈춰요.', features: '모래시계' },
  { id: 4, name: '예측 불가', description: '매번 달라지는 순찰을 피해요.',
    tip: '트릿하우스 두 곳도 모두 완료해요.', features: '무작위 순찰' },
  { id: 5, name: '최후의 밤', description: '30초마다 돌진하는 부우를 피해요!',
    tip: '투명망토로 5초간 몸을 숨겨요.', features: '투명망토 · 돌진' },
];
