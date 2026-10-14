// 망토 효과 중 펌킨을 반투명하게 페이드하는 외형 처리. 재질을 복제해 부우·배경에는 영향이 없다.

// Appearance only: the authoritative effect remains independent of this fade.
// Private material clones prevent a shared GLB material from affecting Boo or scenery.
export function createPumpkinCloak(root, appearance = {}) {
  const { opacityMultiplier = .35, fadeSeconds = .2, emissiveMultiplier = .2,
    lightMultiplier = .1 } = appearance;
  let active = false, amount = 0;
  const meshes = [], lights = [], materials = new Map();

  function release() {
    for (const entry of meshes) {
      entry.node.material = entry.original;
      entry.node.castShadow = entry.castShadow;
    }
    for (const entry of lights) entry.node.intensity = entry.intensity;
    for (const entry of materials.values()) entry.material.dispose();
    meshes.length = lights.length = 0; materials.clear();
  }

  function apply() {
    const fading = amount > 0;
    for (const entry of materials.values()) {
      const material = entry.material;
      const transparent = fading || entry.transparent;
      const depthWrite = fading ? false : entry.depthWrite;
      if (material.transparent !== transparent || material.depthWrite !== depthWrite) material.needsUpdate = true;
      material.transparent = transparent; material.depthWrite = depthWrite;
      material.opacity = entry.opacity * (1 - amount * (1 - opacityMultiplier));
      material.alphaTest = entry.alphaTest * (1 - amount * (1 - opacityMultiplier));
      if (entry.emissiveIntensity != null) material.emissiveIntensity = entry.emissiveIntensity * (1 - amount * (1 - emissiveMultiplier));
    }
    for (const entry of meshes) entry.node.castShadow = fading ? false : entry.castShadow;
    for (const entry of lights) entry.node.intensity = entry.intensity * (1 - amount * (1 - lightMultiplier));
    root.userData.cloakAmount = amount;
    root.userData.cloakOpacityMultiplier = 1 - amount * (1 - opacityMultiplier);
  }

  function refresh() {
    release();
    const clone = original => {
      if (!materials.has(original)) materials.set(original, {
        material: original.clone(), opacity: original.opacity,
        alphaTest: original.alphaTest,
        transparent: original.transparent, depthWrite: original.depthWrite,
        emissiveIntensity: original.emissiveIntensity,
      });
      return materials.get(original).material;
    };
    root.traverse(node => {
      if (node.isMesh && node.material) {
        const original = node.material;
        meshes.push({ node, original, castShadow: node.castShadow });
        node.material = Array.isArray(original) ? original.map(clone) : clone(original);
      }
      if (node.isLight) lights.push({ node, intensity: node.intensity });
    });
    apply();
  }

  refresh();
  return {
    // Release before replacing an asset so its original resources can be disposed.
    release, refresh, dispose: release,
    setActive(value, immediate = false) {
      active = value === true;
      if (immediate) amount = active ? 1 : 0;
      apply();
    },
    update(dt) {
      const target = active ? 1 : 0;
      const step = fadeSeconds > 0 ? Math.max(0, dt) / fadeSeconds : 1;
      amount = target > amount ? Math.min(target, amount + step) : Math.max(target, amount - step);
      apply();
    },
    get transitioning() { return amount !== (active ? 1 : 0); },
  };
}
