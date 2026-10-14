// 레벨 1~5 시각 테마(이름·색·장식 스타일). 규칙과 좌표는 세션 API가 정한다.

// Visual design only. Level rules, object positions and state belong to the session API.
const THEMES = [
  {
    id: 1, name: '호박 장터', slug: 'pumpkin-market', style: 'market',
    background: 0x100f20, floor: 0x373044, wall: 0x9a522d, trim: 0xb98048,
    accent: 0xf39a36, secondary: 0x765486, cloth: 0x73519d,
    light: { ambient: 0.85, moon: 1.35, color: 0xffdec7, ground: 0x403546 },
    exterior: { ground: 0x252235, house: 0x624333, roof: 0x51354f, foliage: 0x77432e,
      foliageLight: 0xa66337, wood: 0x553c32, trim: 0xa47750, brass: 0x956834,
      window: 0xe3a454, groundDetail: 0x504443, far: 0x20202e },
  },
  {
    id: 2, name: '잠꾸러기 유령 묘지', slug: 'ghost-cemetery', style: 'cemetery',
    background: 0x111125, floor: 0x33344c, wall: 0x766781, trim: 0xb1a3b7,
    accent: 0xd7bedf, secondary: 0x82714e, cloth: 0x5d4879,
    light: { ambient: 0.8, moon: 1.3, color: 0xd8d0ff, ground: 0x393348 },
    exterior: { ground: 0x242437, house: 0x615563, roof: 0x55436b, foliage: 0x47435d,
      foliageLight: 0x71627b, wood: 0x4f454a, trim: 0x918294, brass: 0x89734b,
      window: 0xd6a16a, groundDetail: 0x51475d, far: 0x202233 },
  },
  {
    id: 3, name: '거미의 시계공방', slug: 'spider-workshop', style: 'workshop',
    background: 0x0b1b26, floor: 0x23414b, wall: 0x3c777a, trim: 0xe0cda6,
    accent: 0xc49a54, secondary: 0x657f7c, cloth: 0x30535d,
    light: { ambient: 0.85, moon: 1.4, color: 0xd0e8eb, ground: 0x243c43 },
    exterior: { ground: 0x1b3038, house: 0x52625b, roof: 0x285962, foliage: 0x294d50,
      foliageLight: 0x497174, wood: 0x595247, trim: 0x9a9274, brass: 0xa17d43,
      window: 0xdfa45e, groundDetail: 0x344e4f, far: 0x152a34 },
  },
  {
    id: 4, name: '마녀의 버섯 정원', slug: 'mushroom-garden', style: 'garden',
    background: 0x0e1918, floor: 0x303e32, wall: 0x627147, trim: 0xa38c56,
    accent: 0xb94766, secondary: 0x93994e, cloth: 0xe1d4b2,
    light: { ambient: 0.85, moon: 1.4, color: 0xe0e5c4, ground: 0x2e3b2e },
    exterior: { ground: 0x222f26, house: 0x938369, roof: 0x934552, foliage: 0x344e3b,
      foliageLight: 0x68784b, wood: 0x605339, trim: 0xb0a27e, brass: 0x96804b,
      window: 0xe3ad65, groundDetail: 0x4c5e3e, far: 0x1a2b24 },
  },
  {
    id: 5, name: '부우의 담요 성채', slug: 'blanket-fortress', style: 'fortress',
    background: 0x0e1022, floor: 0x2a3049, wall: 0x3d4979, trim: 0xd7c8ad,
    accent: 0xe8bc6d, secondary: 0x7c6b96, cloth: 0x283758,
    light: { ambient: 0.85, moon: 1.35, color: 0xd6dcff, ground: 0x303147 },
    exterior: { ground: 0x21263a, house: 0x666174, roof: 0x354465, foliage: 0x343c59,
      foliageLight: 0x53577b, wood: 0x514952, trim: 0xab9a82, brass: 0xa18a59,
      window: 0xdba065, groundDetail: 0x41435f, far: 0x1a2033 },
  },
];

export const LEVEL_THEMES = Object.freeze(Object.fromEntries(THEMES.map((theme) => [theme.id,
  Object.freeze({ ...theme, wallHeight: 0.2, light: Object.freeze(theme.light),
    // Local model layout only; map anchors are read from layout.art_zones.
    interactions: Object.freeze({
      treat: { houseOffset: [.63, 0], horuseYawRad: -Math.PI / 2, houseScale: .60,
        celebration: ![4, 5].includes(theme.id),
        fence: { minX: -.36, maxX: .96, z: .40, height: .12 } },
      // Model-local layout only; authoritative pad anchors/radii come from the
      // session. Both left watchpost houses replace one visible fence section.
      // Each theme receives its own object/offset: editing a skin cannot mutate level 4.
      treatById: [4, 5].includes(theme.id) ? {
        // The session-aware wall mount overrides this standalone art fallback.
        'treat-4-2': { houseOffset: [-1.23, -.95], houseYawRad: Math.atan2(1.28, .95),
          houseScale: .552, fence: null,
          houseStyle: theme.id === 4 ? 'mushroom-watchpost' : 'blanket-watchpost',
          progressLights: 'window-door-lantern',
          // Screenshot-matched ground translation of the assembled Lv5 house.
          // Applied after aiming/cutting: preserves yaw, height, pad and webcam.
          ...(theme.id === 5 ? { houseVisualOffset: [-.09056867, -.28981624] } : {}),
          // Measured art offsets from the existing left webcam, in world X/Z.
          // Keep the original cut fixed even when the visual house moves away;
          // occupancy is unchanged and this is not a new walkable exit.
          // 웹캠 id는 레벨 YAML art_zones.webcam의 id이며 ROS 웹캠 출처와 같은 webcam1/webcam2다(2026-10-14).
          // 옛 id: webcam-2-1(왼쪽) → webcam2, webcam-3-2(오른쪽) → webcam1. 세션의 id와 다르면 집 위치를 못 찾아 오류가 난다.
          wallMount: { webcamId: 'webcam2',
            // Lv5: map +Y 4cm is world -Z 4cm. Keep the fence cut in place.
            offset: [-.325, theme.id === 5 ? .06 : .10],
            opening: { offset: [.025, theme.id === 5 ? .04 : 0], size: [.45, .15] } },
        }, // House only: previous .46 × 1.2; pad stays unscaled.
      } : {},
      watcher: { modelScale: .65 },
      // The garden/fortress left cats sit on their houses. The webcam root and fan
      // continue to use the session anchor, heading and dimensions unchanged.
      watcherById: [4, 5].includes(theme.id) ? {
        // 왼쪽 웹캠 = webcam2(옛 webcam-2-1). 키는 세션 art_zones.webcam의 id와 같아야 적용된다.
        'webcam2': { pedestal: false,
          figureStyle: theme.id === 4 ? 'cottage-cat' : 'blanket-cat',
          roofMount: { treatId: 'treat-4-2' } },
      } : {},
      hourglass: { modelScale: .42 },
      cloak: { modelScale: .42 },
    }),
    characterEffects: Object.freeze({
      cloak: { opacityMultiplier: .35, fadeSeconds: .2, emissiveMultiplier: .2, lightMultiplier: .1 },
    }),
    exterior: Object.freeze({ ...theme.exterior,
      // Art spacing only. These never become colliders or game YAML objects.
      seed: 417, borderGap: 0.12, nearSpacing: 0.42, clusterSpacing: 1.65, extent: 9,
      hazeStart: 3.5, hazeEnd: 10, windowIntensity: 0.34,
    }),
  }),
])));

export function getLevelTheme(level) {
  return LEVEL_THEMES[Number(level)] ?? LEVEL_THEMES[1];
}
