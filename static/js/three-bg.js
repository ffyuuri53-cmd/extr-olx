// Three.js 3D Background - Otimizado (Baixo Consumo de GPU/CPU, Pausa em Aba Oculta, Desativado em Mobile)
(function() {
  const canvas = document.getElementById('three-bg-canvas');
  if (!canvas || typeof THREE === 'undefined') return;

  const isMobileOrReduced =
    window.innerWidth < 960 ||
    window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
    /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent);

  // Em mobile ou modo econômico, oculta o canvas WebGL para manter scroll 60fps sem travamentos
  if (isMobileOrReduced) {
    canvas.style.display = 'none';
    return;
  }

  const isLowEnd = navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 4;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.1, 1000);
  camera.position.set(0, 15, 75);

  const renderer = new THREE.WebGLRenderer({
    canvas: canvas,
    alpha: true,
    antialias: false,
    powerPreference: "low-power"
  });
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(1);

  // 1. Wireframe Plane Leve
  const segments = isLowEnd ? 8 : 12;
  const planeGeo = new THREE.PlaneGeometry(160, 160, segments, segments);
  const planeMat = new THREE.MeshBasicMaterial({
    color: 0x3a3532,
    wireframe: true,
    transparent: true,
    opacity: 0.09
  });
  const planeMesh = new THREE.Mesh(planeGeo, planeMat);
  planeMesh.rotation.x = -Math.PI / 2.3;
  planeMesh.position.y = -22;
  scene.add(planeMesh);

  // 2. Partículas sutis
  const particleCount = isLowEnd ? 24 : 42;
  const geometry = new THREE.BufferGeometry();
  const positions = new Float32Array(particleCount * 3);
  const velocities = [];

  for (let i = 0; i < particleCount * 3; i += 3) {
    positions[i] = (Math.random() - 0.5) * 140;
    positions[i + 1] = (Math.random() - 0.5) * 80 + 10;
    positions[i + 2] = (Math.random() - 0.5) * 60;

    velocities.push({
      x: (Math.random() - 0.5) * 0.03,
      y: (Math.random() - 0.5) * 0.03,
      z: (Math.random() - 0.5) * 0.03
    });
  }

  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));

  const material = new THREE.PointsMaterial({
    color: 0xe25a2b,
    size: 1.5,
    transparent: true,
    opacity: 0.25,
    blending: THREE.AdditiveBlending
  });

  const particleSystem = new THREE.Points(geometry, material);
  scene.add(particleSystem);

  let targetX = 0;
  let targetY = 0;
  let currentX = 0;
  let currentY = 0;

  window.addEventListener('mousemove', (e) => {
    targetX = (e.clientX - window.innerWidth / 2) * 0.008;
    targetY = (e.clientY - window.innerHeight / 2) * 0.008;
  }, { passive: true });

  window.addEventListener('resize', () => {
    if (window.innerWidth < 960) {
      canvas.style.display = 'none';
      return;
    }
    canvas.style.display = 'block';
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  }, { passive: true });

  let lastFrameTime = 0;
  const frameInterval = 1000 / 24; // 24fps suave para fundo ambiente sem pesar na GPU

  function animate(timestamp) {
    requestAnimationFrame(animate);
    if (document.hidden || canvas.style.display === 'none') return;
    if (timestamp - lastFrameTime < frameInterval) return;
    lastFrameTime = timestamp;

    const pos = geometry.attributes.position.array;
    for (let i = 0; i < particleCount; i++) {
      const idx = i * 3;
      pos[idx] += velocities[i].x;
      pos[idx + 1] += velocities[i].y;
      pos[idx + 2] += velocities[i].z;

      if (Math.abs(pos[idx]) > 70) velocities[i].x *= -1;
      if (Math.abs(pos[idx + 1]) > 40) velocities[i].y *= -1;
      if (Math.abs(pos[idx + 2]) > 30) velocities[i].z *= -1;
    }
    geometry.attributes.position.needsUpdate = true;

    planeMesh.rotation.z += 0.0006;
    currentX += (targetX - currentX) * 0.06;
    currentY += (targetY - currentY) * 0.06;

    camera.position.x = currentX;
    camera.position.y = 15 - currentY;
    camera.lookAt(0, 0, 0);

    renderer.render(scene, camera);
  }

  requestAnimationFrame(animate);
})();
