// 맵 바깥 마을·숲 장식과 바닥을 장면에 배치한다. 안개는 장식 재질에만 적용한다.

import * as THREE from 'three';
import { createExteriorModelKit } from './exteriorModels.js';
import { planExterior } from './exteriorLayout.js';

// Haze belongs only to scenery materials. No scene-wide fog, blur, exposure or
// light changes: characters, candy, EXIT, walls and HUD keep their original look.
function addExteriorHaze(material, bounds, theme) {
  const { hazeStart, hazeEnd } = theme.exterior;
  material.onBeforeCompile = (shader) => {
    shader.uniforms.exteriorBounds = { value: new THREE.Vector4(bounds.minX, bounds.minZ, bounds.maxX, bounds.maxZ) };
    shader.uniforms.exteriorHaze = { value: new THREE.Vector2(hazeStart, hazeEnd) };
    shader.uniforms.exteriorHazeColor = { value: new THREE.Color(theme.background) };
    shader.vertexShader = `varying vec3 vExteriorPosition;\n${shader.vertexShader}`.replace('#include <project_vertex>', `
      #include <project_vertex>
      vec4 exteriorPosition = vec4(transformed, 1.0);
      #ifdef USE_INSTANCING
        exteriorPosition = instanceMatrix * exteriorPosition;
      #endif
      vExteriorPosition = (modelMatrix * exteriorPosition).xyz;
    `);
    shader.fragmentShader = `varying vec3 vExteriorPosition;
      uniform vec4 exteriorBounds;
      uniform vec2 exteriorHaze;
      uniform vec3 exteriorHazeColor;
      ${shader.fragmentShader}`.replace('#include <opaque_fragment>', `
      vec2 outside = max(max(exteriorBounds.xy - vExteriorPosition.xz,
        vExteriorPosition.xz - exteriorBounds.zw), vec2(0.0));
      float haze = smoothstep(exteriorHaze.x, exteriorHaze.y, length(outside));
      outgoingLight = mix(outgoingLight, exteriorHazeColor, haze * 0.94);
      #include <opaque_fragment>
    `);
  };
  material.customProgramCacheKey = () => 'exterior-distance-haze-v1';
}

// Ground coverage derives from the real camera frustum; a wide viewport or the
// overview camera cannot reveal another hard edge. UVs remain world-anchored.
export function cameraGroundBounds(camera, groundY = -0.008) {
  camera.updateMatrixWorld(true);
  const ray = new THREE.Raycaster();
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -groundY);
  const bounds = new THREE.Box3();
  for (const x of [-1, 1]) for (const y of [-1, 1]) {
    ray.setFromCamera(new THREE.Vector2(x, y), camera);
    const point = ray.ray.intersectPlane(plane, new THREE.Vector3());
    if (point) bounds.expandByPoint(point);
  }
  return bounds;
}

/** Visual-only surroundings. exclusions are renderer footprints, never API guesses. */
export function createExteriorEnvironment(map, theme, { floor, exclusions = [] } = {}) {
  const group = new THREE.Group();
  group.name = `exterior-environment-${theme.slug}`;
  const kit = createExteriorModelKit(theme);
  const plan = planExterior(map, { ...theme.exterior, footprints: kit.footprints }, exclusions);
  const batches = new Map();
  for (const placement of plan.placements) {
    const model = kit.create(placement.kind, { variant: placement.variant ?? 0, far: placement.band === 'far' });
    model.position.set(placement.x, 0, placement.z);
    model.rotation.y = placement.yaw;
    model.scale.setScalar(placement.scale);
    model.updateMatrixWorld(true);
    model.traverse((node) => {
      if (!node.isMesh) return;
      const key = `${node.geometry.uuid}:${node.material.uuid}`;
      if (!batches.has(key)) batches.set(key, { geometry: node.geometry, material: node.material, matrices: [] });
      batches.get(key).matrices.push(node.matrixWorld.clone());
    });
  }
  const materials = new Set();
  for (const batch of batches.values()) {
    const mesh = new THREE.InstancedMesh(batch.geometry, batch.material, batch.matrices.length);
    mesh.name = `exterior-${batch.material.name || 'felt'}-instances`;
    batch.matrices.forEach((matrix, index) => mesh.setMatrixAt(index, matrix));
    mesh.instanceMatrix.setUsage(THREE.StaticDrawUsage);
    mesh.computeBoundingSphere();
    // Scenery never changes gameplay light/shadow visibility.
    mesh.castShadow = mesh.receiveShadow = false;
    group.add(mesh);
    materials.add(batch.material);
  }
  materials.forEach((material) => addExteriorHaze(material, plan.bounds, theme));
  kit.disposeUnused?.();

  // Match the existing floor at its seam without changing its occupied shape or
  // game coordinates. The same texture image and repeat phase continue outside.
  const source = floor?.material;
  const relief = source?.map?.clone();
  const groundMaterial = new THREE.MeshStandardMaterial({ color: source?.color ?? theme.floor,
    roughness: 1, map: relief ?? null, bumpMap: relief ?? null, bumpScale: source?.bumpScale ?? 0.004 });
  addExteriorHaze(groundMaterial, plan.bounds, theme);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), groundMaterial);
  ground.name = 'exterior-continuous-ground';
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.008;
  ground.receiveShadow = true;
  group.add(ground);
  const groundBounds = { ...plan.groundBounds };
  function applyGroundBounds() {
    const width = groundBounds.maxX - groundBounds.minX, depth = groundBounds.maxZ - groundBounds.minZ;
    ground.scale.set(width, depth, 1);
    ground.position.x = (groundBounds.minX + groundBounds.maxX) / 2;
    ground.position.z = (groundBounds.minZ + groundBounds.maxZ) / 2;
    if (relief) {
      const tileX = (plan.bounds.maxX - plan.bounds.minX) / source.map.repeat.x;
      const tileZ = (plan.bounds.maxZ - plan.bounds.minZ) / source.map.repeat.y;
      relief.repeat.set(width / tileX, depth / tileZ);
      relief.offset.set((groundBounds.minX - plan.bounds.minX) / tileX, (plan.bounds.maxZ - groundBounds.maxZ) / tileZ);
      relief.updateMatrix();
    }
  }
  applyGroundBounds();
  const previousWorld = new THREE.Matrix4(), previousProjection = new THREE.Matrix4();
  function update(camera) {
    camera.updateMatrixWorld(true);
    if (previousWorld.equals(camera.matrixWorld) && previousProjection.equals(camera.projectionMatrix)) return;
    previousWorld.copy(camera.matrixWorld); previousProjection.copy(camera.projectionMatrix);
    const visible = cameraGroundBounds(camera, ground.position.y);
    if (visible.isEmpty()) return;
    const next = { minX: Math.min(groundBounds.minX, visible.min.x - 2), maxX: Math.max(groundBounds.maxX, visible.max.x + 2),
      minZ: Math.min(groundBounds.minZ, visible.min.z - 2), maxZ: Math.max(groundBounds.maxZ, visible.max.z + 2) };
    if (Object.keys(next).some((key) => next[key] !== groundBounds[key])) {
      Object.assign(groundBounds, next); applyGroundBounds();
    }
  }
  group.userData = { decorativeOnly: true, plan, groundBounds, drawBatches: batches.size,
    instanceCount: [...batches.values()].reduce((sum, batch) => sum + batch.matrices.length, 0) };
  return { group, update };
}
