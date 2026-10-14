import * as THREE from 'three';

export const DEFAULT_EXIT_CELEBRATION_SETTINGS = Object.freeze({
  durationSeconds: 2.8,
  sideMargin: 0.12,
  launchIntervalSeconds: 0.42,
  riseSeconds: 0.38,
  rocketHeight: 0.74,
  burstSpread: 0.22,
  confettiHeight: 0.68,
  confettiSpread: 0.34,
});

const PALETTE = [0xffdc72, 0xffefb2, 0x8fffd3, 0xffa9db];
const SPARKS_PER_ROCKET = 16;
const TRAIL_POINTS = 6;
const CONFETTI_PER_WAVE = 16;
const RIBBONS_PER_WAVE = 8;
const FAN_SPARKLES_PER_WAVE = 12;
const clamp01 = (value) => Math.max(0, Math.min(1, value));
const smoothstep = (value) => { const t = clamp01(value); return t * t * (3 - 2 * t); };

// A fixed seed makes a resumed animation seek to the same positions. There are
// no scheduled callbacks, so a removed scene cannot emit into a later round.
function randomSource() {
  let seed = 0x14c1ea;
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 0x100000000;
  };
}

function pointMaterial() {
  return new THREE.ShaderMaterial({
    uniforms: { viewportHeight: { value: 800 } },
    vertexShader: `
      attribute vec3 particleColor;
      attribute float particleOpacity;
      attribute float particleSize;
      attribute float sparkle;
      uniform float viewportHeight;
      varying vec3 vColor;
      varying float vOpacity;
      varying float vSparkle;
      void main() {
        vec4 viewPosition = modelViewMatrix * vec4(position, 1.0);
        gl_Position = projectionMatrix * viewPosition;
        float distanceScale = projectionMatrix[2][3] == -1.0 ? max(0.08, -viewPosition.z) : 1.0;
        gl_PointSize = clamp(particleSize * viewportHeight * abs(projectionMatrix[1][1])
          / (2.0 * distanceScale), 1.0, 32.0);
        vColor = particleColor;
        vOpacity = particleOpacity;
        vSparkle = sparkle;
      }
    `,
    fragmentShader: `
      varying vec3 vColor;
      varying float vOpacity;
      varying float vSparkle;
      void main() {
        vec2 p = gl_PointCoord - 0.5;
        float roundGlow = 1.0 - smoothstep(0.08, 0.5, length(p));
        float crossGlow = max(
          (1.0 - smoothstep(0.025, 0.12, abs(p.x))) * (1.0 - smoothstep(0.1, 0.5, abs(p.y))),
          (1.0 - smoothstep(0.025, 0.12, abs(p.y))) * (1.0 - smoothstep(0.1, 0.5, abs(p.x)))
        );
        float alpha = mix(roundGlow, max(roundGlow * 0.55, crossGlow), vSparkle) * vOpacity;
        if (alpha < 0.01) discard;
        gl_FragColor = vec4(vColor, alpha);
        #include <colorspace_fragment>
      }
    `,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
    blending: THREE.AdditiveBlending,
  });
}

function confettiMaterial() {
  return new THREE.ShaderMaterial({
    vertexShader: `
      attribute vec3 fragmentColor;
      attribute float fragmentOpacity;
      varying vec3 vColor;
      varying float vOpacity;
      void main() {
        vColor = fragmentColor;
        vOpacity = fragmentOpacity;
        gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      varying vec3 vColor;
      varying float vOpacity;
      void main() {
        if (vOpacity < 0.01) discard;
        gl_FragColor = vec4(vColor, vOpacity);
        #include <colorspace_fragment>
      }
    `,
    side: THREE.DoubleSide,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
}

/** Local x is the door normal, local z its width, and local y points upward. */
export function createExitCelebration({ halfWidth, settings = {} }) {
  const config = Object.freeze({ ...DEFAULT_EXIT_CELEBRATION_SETTINGS, ...settings });
  const group = new THREE.Group();
  group.name = 'exit-clear-celebration';
  group.visible = false;
  const random = randomSource();
  const colors = PALETTE.map((hex) => new THREE.Color(hex));
  const sideDistance = Math.max(0, halfWidth) + config.sideMargin;
  const rockets = [];
  for (let pulse = 0; pulse < 3; pulse++) {
    for (const side of [-1, 1]) {
      rockets.push({
        side,
        start: pulse * config.launchIntervalSeconds,
        x: 0.025 + pulse * 0.025,
        z: side * (sideDistance + pulse * 0.022),
        height: config.rocketHeight + (pulse % 2) * 0.07,
      });
    }
  }

  const particlePlans = [];
  for (const rocket of rockets) {
    for (let tail = 0; tail < TRAIL_POINTS; tail++) {
      particlePlans.push({ kind: 'rocket', rocket, tail, color: 0, size: tail === 0 ? 0.033 : 0.016 });
    }
    for (let index = 0; index < SPARKS_PER_ROCKET; index++) {
      const angle = index * Math.PI * 2 / SPARKS_PER_ROCKET + random() * 0.25;
      const speed = config.burstSpread * (0.65 + random() * 0.55);
      particlePlans.push({
        kind: 'burst', rocket,
        color: index % 3 === 0 ? 2 + (index % 2) : index % 2,
        size: 0.018 + random() * 0.014,
        vx: Math.cos(angle) * speed * 0.65,
        vy: Math.sin(angle) * speed + 0.08,
        vz: Math.cos(angle + 0.7) * speed * 0.65,
        life: 0.75 + random() * 0.25,
        twinkle: random() * Math.PI * 2,
      });
    }
  }

  const sheetPlans = [];
  const ribbonPlans = [];
  for (let wave = 0; wave < 2; wave++) {
    const start = config.riseSeconds + wave * config.launchIntervalSeconds;
    const life = Math.max(0.25, config.durationSeconds - start - 0.08);
    const fanPlan = (index, total) => {
      const side = index % 2 ? 1 : -1;
      const fan = (Math.floor(index / 2) + 1) / (total / 2 + 1);
      return {
        start, life, side,
        x: (random() - 0.5) * 0.06,
        z: side * 0.05,
        y: config.confettiHeight + random() * 0.045,
        vx: (random() - 0.5) * 0.08,
        vy: 0.12 + random() * 0.15,
        vz: side * config.confettiSpread * (0.25 + fan * 0.75),
        phase: random() * Math.PI * 2,
        spin: 2.2 + random() * 2.4,
        color: index % PALETTE.length,
      };
    };
    for (let index = 0; index < CONFETTI_PER_WAVE; index++) sheetPlans.push(fanPlan(index, CONFETTI_PER_WAVE));
    for (let index = 0; index < RIBBONS_PER_WAVE; index++) ribbonPlans.push(fanPlan(index, RIBBONS_PER_WAVE));
    for (let index = 0; index < FAN_SPARKLES_PER_WAVE; index++) {
      particlePlans.push({ ...fanPlan(index, FAN_SPARKLES_PER_WAVE), kind: 'fan', size: 0.023 });
    }
  }

  const positions = new Float32Array(particlePlans.length * 3);
  const particleColors = new Float32Array(particlePlans.length * 3);
  const opacities = new Float32Array(particlePlans.length);
  const sizes = new Float32Array(particlePlans.length);
  const sparkle = new Float32Array(particlePlans.length);
  particlePlans.forEach((plan, index) => {
    colors[plan.color].toArray(particleColors, index * 3);
    sizes[index] = plan.size;
    sparkle[index] = plan.kind === 'rocket' ? 0 : 1;
  });
  const pointGeometry = new THREE.BufferGeometry();
  pointGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3).setUsage(THREE.DynamicDrawUsage));
  pointGeometry.setAttribute('particleColor', new THREE.BufferAttribute(particleColors, 3));
  pointGeometry.setAttribute('particleOpacity', new THREE.BufferAttribute(opacities, 1).setUsage(THREE.DynamicDrawUsage));
  pointGeometry.setAttribute('particleSize', new THREE.BufferAttribute(sizes, 1));
  pointGeometry.setAttribute('sparkle', new THREE.BufferAttribute(sparkle, 1));
  const glowMaterial = pointMaterial();
  const points = new THREE.Points(pointGeometry, glowMaterial);
  points.name = 'exit-fireworks-and-sparkles';
  points.frustumCulled = false;
  points.renderOrder = 22;
  const viewport = new THREE.Vector2();
  points.onBeforeRender = (renderer) => {
    renderer.getDrawingBufferSize(viewport);
    glowMaterial.uniforms.viewportHeight.value = viewport.y;
  };
  group.add(points);

  const paperMaterial = confettiMaterial();
  const transform = new THREE.Object3D();
  const createFragments = (name, plans, width, length) => {
    const geometry = new THREE.PlaneGeometry(width, length);
    const tint = new Float32Array(plans.length * 3);
    const alpha = new Float32Array(plans.length);
    plans.forEach((plan, index) => colors[plan.color].toArray(tint, index * 3));
    geometry.setAttribute('fragmentColor', new THREE.InstancedBufferAttribute(tint, 3));
    geometry.setAttribute('fragmentOpacity', new THREE.InstancedBufferAttribute(alpha, 1).setUsage(THREE.DynamicDrawUsage));
    const mesh = new THREE.InstancedMesh(geometry, paperMaterial, plans.length);
    mesh.name = name;
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled = false;
    mesh.renderOrder = 21;
    group.add(mesh);
    return { mesh, plans, alpha };
  };
  const sheets = createFragments('exit-clear-confetti', sheetPlans, 0.022, 0.027);
  const ribbons = createFragments('exit-clear-ribbons', ribbonPlans, 0.01, 0.058);
  const fragments = [sheets, ribbons];

  let elapsed = 0;
  let active = false;
  let disposed = false;
  let playCount = 0;
  const syncMetadata = (visibleParticleCount = 0, visibleConfettiCount = 0) => {
    Object.assign(group.userData, {
      active, elapsedSeconds: elapsed, playCount,
      fireworkCount: rockets.length,
      confettiCount: sheetPlans.length + ribbonPlans.length,
      visibleParticleCount, visibleConfettiCount,
    });
  };
  group.userData.sideAnchors = [-1, 1].map((side) => ({ x: 0, y: 0.02, z: side * sideDistance }));
  group.userData.settings = config;

  const sample = () => {
    let visibleParticles = 0;
    particlePlans.forEach((plan, index) => {
      let x = 0, y = 0, z = 0, alpha = 0;
      if (plan.kind === 'rocket') {
        const age = elapsed - plan.rocket.start;
        if (age >= 0 && age < config.riseSeconds) {
          const progress = age / config.riseSeconds;
          x = plan.rocket.x;
          y = Math.max(0.018, 0.025 + plan.rocket.height * progress - plan.tail * 0.025);
          z = plan.rocket.z;
          alpha = (1 - plan.tail / TRAIL_POINTS) * smoothstep(progress * 7) * (1 - smoothstep((progress - 0.87) / 0.13));
        }
      } else if (plan.kind === 'burst') {
        const age = elapsed - plan.rocket.start - config.riseSeconds;
        if (age >= 0 && age < plan.life) {
          x = plan.rocket.x + plan.vx * age;
          y = 0.025 + plan.rocket.height + plan.vy * age - 0.27 * age * age;
          z = plan.rocket.z + plan.vz * age;
          const twinkle = 0.7 + 0.3 * Math.sin(age * 21 + plan.twinkle) ** 2;
          alpha = (1 - smoothstep(age / plan.life)) * twinkle;
        }
      } else {
        const age = elapsed - plan.start;
        if (age >= 0 && age < plan.life) {
          x = plan.x + plan.vx * age;
          y = plan.y + plan.vy * age - 0.13 * age * age;
          z = plan.z + plan.vz * age;
          alpha = (1 - smoothstep((age / plan.life - 0.4) / 0.6))
            * (0.5 + 0.5 * Math.sin(age * 15 + plan.phase) ** 2);
        }
      }
      positions[index * 3] = x;
      positions[index * 3 + 1] = y;
      positions[index * 3 + 2] = z;
      opacities[index] = alpha;
      if (alpha > 0.01) visibleParticles++;
    });
    pointGeometry.attributes.position.needsUpdate = true;
    pointGeometry.attributes.particleOpacity.needsUpdate = true;

    let visibleConfetti = 0;
    for (const pool of fragments) {
      pool.plans.forEach((plan, index) => {
        const age = elapsed - plan.start;
        const visible = age >= 0 && age < plan.life;
        pool.alpha[index] = visible ? 1 - smoothstep((age / plan.life - 0.55) / 0.45) : 0;
        if (visible) {
          transform.position.set(
            plan.x + plan.vx * age + Math.sin(age * 5 + plan.phase) * 0.013,
            plan.y + plan.vy * age - 0.15 * age * age,
            plan.z + plan.vz * age + Math.sin(age * 4 + plan.phase) * 0.018,
          );
          transform.rotation.set(plan.phase + age * plan.spin, plan.phase * 0.7 + age * 1.3, age * plan.spin * plan.side);
          transform.scale.setScalar(1);
        } else {
          transform.scale.setScalar(0);
        }
        transform.updateMatrix();
        pool.mesh.setMatrixAt(index, transform.matrix);
        if (pool.alpha[index] > 0.01) visibleConfetti++;
      });
      pool.mesh.instanceMatrix.needsUpdate = true;
      pool.mesh.geometry.attributes.fragmentOpacity.needsUpdate = true;
    }
    syncMetadata(visibleParticles, visibleConfetti);
  };
  syncMetadata();

  return {
    group,
    settings: config,
    get active() { return active; },
    start(elapsedSeconds = 0) {
      if (disposed || active) return false;
      elapsed = Math.max(0, Number.isFinite(elapsedSeconds) ? elapsedSeconds : 0);
      if (elapsed >= config.durationSeconds) { syncMetadata(); return false; }
      playCount++;
      active = true;
      group.visible = true;
      sample();
      return true;
    },
    update(deltaSeconds) {
      if (disposed || !active) return;
      elapsed = Math.min(config.durationSeconds, elapsed + Math.max(0, Number.isFinite(deltaSeconds) ? deltaSeconds : 0));
      if (elapsed >= config.durationSeconds) {
        active = false;
        group.visible = false;
        syncMetadata();
      } else {
        sample();
      }
    },
    reset() {
      if (disposed) return;
      elapsed = 0;
      active = false;
      playCount = 0;
      group.visible = false;
      opacities.fill(0);
      pointGeometry.attributes.particleOpacity.needsUpdate = true;
      for (const pool of fragments) {
        pool.alpha.fill(0);
        pool.mesh.geometry.attributes.fragmentOpacity.needsUpdate = true;
      }
      syncMetadata();
    },
    dispose() {
      if (disposed) return;
      active = false;
      disposed = true;
      group.visible = false;
      group.removeFromParent();
      points.onBeforeRender = () => {};
      pointGeometry.dispose();
      glowMaterial.dispose();
      for (const pool of fragments) {
        pool.mesh.dispose();
        pool.mesh.geometry.dispose();
      }
      paperMaterial.dispose();
      group.clear();
      syncMetadata();
    },
  };
}
