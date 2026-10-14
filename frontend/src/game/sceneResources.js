// 3D 장면을 치울 때 그래픽 메모리를 깨끗이 돌려주는 청소 함수: 장면을 정리할 때 지오메트리·재질·텍스처를 공유분까지 한 번씩만 dispose 한다.

// Each scene owns its resources; clones may share geometry/material/texture.
// Dispose each shared resource once, including textures loaded by GLTFLoader.
export function disposeScene(root) {
  const geometries = new Set(), materials = new Set(), textures = new Set();
  root.traverse((object) => {
    if (object.geometry) geometries.add(object.geometry);
    for (const material of [].concat(object.material ?? [])) materials.add(material);
    if (object.isLight) object.dispose?.();
    if (object.isInstancedMesh) object.dispose();
  });
  for (const material of materials) {
    for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
    for (const uniform of Object.values(material.uniforms ?? {})) {
      if (uniform.value?.isTexture) textures.add(uniform.value);
    }
    material.dispose();
  }
  geometries.forEach((geometry) => geometry.dispose());
  textures.forEach((texture) => { texture.dispose(); texture.source?.data?.close?.(); });
}
