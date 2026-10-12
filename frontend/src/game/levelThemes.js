// Visual design only. Level rules, object positions and state belong to the session API.
const THEMES = [
  {
    id: 1, name: '호박 장터', slug: 'pumpkin-market', style: 'market',
    background: 0x100f20, floor: 0x373044, wall: 0x9a522d, trim: 0xb98048,
    accent: 0xf39a36, secondary: 0x765486, cloth: 0x73519d,
    light: { ambient: 0.85, moon: 1.35, color: 0xffdec7, ground: 0x403546 },
  },
  {
    id: 2, name: '잠꾸러기 유령 묘지', slug: 'ghost-cemetery', style: 'cemetery',
    background: 0x111125, floor: 0x33344c, wall: 0x766781, trim: 0xb1a3b7,
    accent: 0xd7bedf, secondary: 0x82714e, cloth: 0x5d4879,
    light: { ambient: 0.8, moon: 1.3, color: 0xd8d0ff, ground: 0x393348 },
  },
  {
    id: 3, name: '거미의 시계공방', slug: 'spider-workshop', style: 'workshop',
    background: 0x0b1b26, floor: 0x23414b, wall: 0x3c777a, trim: 0xe0cda6,
    accent: 0xc49a54, secondary: 0x657f7c, cloth: 0x30535d,
    light: { ambient: 0.85, moon: 1.4, color: 0xd0e8eb, ground: 0x243c43 },
  },
  {
    id: 4, name: '마녀의 버섯 정원', slug: 'mushroom-garden', style: 'garden',
    background: 0x0e1918, floor: 0x303e32, wall: 0x627147, trim: 0xa38c56,
    accent: 0xb94766, secondary: 0x93994e, cloth: 0xe1d4b2,
    light: { ambient: 0.85, moon: 1.4, color: 0xe0e5c4, ground: 0x2e3b2e },
  },
  {
    id: 5, name: '부우의 담요 성채', slug: 'blanket-fortress', style: 'fortress',
    background: 0x0e1022, floor: 0x2a3049, wall: 0x3d4979, trim: 0xd7c8ad,
    accent: 0xe8bc6d, secondary: 0x7c6b96, cloth: 0x283758,
    light: { ambient: 0.85, moon: 1.35, color: 0xd6dcff, ground: 0x303147 },
  },
];

export const LEVEL_THEMES = Object.freeze(Object.fromEntries(THEMES.map((theme) => [theme.id,
  Object.freeze({ ...theme, wallHeight: 0.2, light: Object.freeze(theme.light) }),
])));

export function getLevelTheme(level) {
  return LEVEL_THEMES[Number(level)] ?? LEVEL_THEMES[1];
}
