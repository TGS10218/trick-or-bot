// 펌킨·부우 모델을 장면마다 하나씩 만들어 묶는다.

import { createBooModel } from './booModel.js';
import { createPumpkinModel } from './pumpkinModel.js';

// Each scene owns its character assets and their loading fallbacks.
export function createCharacterModels() {
  const pumpkin = createPumpkinModel();
  const boo = createBooModel();
  return {
    pumpkin: pumpkin.group,
    boo: boo.group,
    replacePumpkinAsset: pumpkin.setAsset,
    replaceBooAsset: boo.setAsset,
    pumpkinAnimation: pumpkin,
    booAnimation: boo,
  };
}
