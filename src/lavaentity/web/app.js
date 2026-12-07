// lava-entity viewer: WebGL point cloud + semantic entity explorer.
// No build step: ES modules + import map, three.js is vendored under ./vendor.
import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';

const $ = (sel) => document.querySelector(sel);
const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)
  ? '—' : Number(v).toFixed(d));
const disp = (v, d = 2) => {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'string') return v;
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(d) : '—';
};

// ------------------------------------------------------------------ state
const S = {
  meta: null, entities: [], classes: [], topology: [],
  visible: new Set(), selected: 0, mode: 0,
  clip: { axis: 'off', t: 0.55 },
  filter: { text: '', sort: 'area', cls: null },
  three: null, points: null, mainMat: null, pickMat: null,
  pickRT: null, camera: null, controls: null, renderer: null, scene: null,
  raycaster: new THREE.Raycaster(), pointer: new THREE.Vector2(),
  bounds3: null, hoverTimer: 0, lastPick: -1, fps: 0,
};

const LABELS = {
  area_m2: ['投影面积', ' m²'], perimeter_m: ['周长', ' m'], length_m: ['长轴', ' m'],
  width_m: ['短轴', ' m'], elongation: ['延伸率', ''], compactness: ['紧凑度', ''],
  orientation_deg: ['走向', '°'], depth_m: ['最大深度', ' m'], height_m: ['隆起高度', ' m'],
  relief_m: ['相对起伏', ' m'], slope_deg: ['平均坡度', '°'], roughness_m: ['粗糙度', ' m'],
  n_points: ['点云数', ''], volume_m3: ['体积', ' m³'], width_depth_ratio: ['宽深比', ''],
  form: ['剖面形态', ''], quality: ['数据质量', ''], valid_fraction: ['有效数据', ''],
  gap_fraction: ['空洞邻接', ''], cx: ['中心 X', ' m'], cy: ['中心 Y', ' m'],
  cz: ['中心高程', ' m'], slope_fine_deg: ['细尺度坡度', '°'], convexity_1m: ['凸度', ' /m'],
  flat_fraction: ['平底占比', ''],
};

const MODE_NAME = ['语义类别', '真彩色', '高程', '单个实体'];

// --------------------------------------------------------------- shaders
const VERT = /* glsl */`
  attribute float aClass;
  attribute float aEntity;
  attribute vec3 aColor;
  varying float vClass;
  varying float vEntity;
  varying vec3 vColor;
  varying float vHeight;
  varying vec3 vPos;
  uniform float uSize;
  uniform float uPixelRatio;
  uniform float uHeightMin;
  uniform float uHeightRange;
  void main() {
    vClass = aClass;
    vEntity = aEntity;
    vColor = aColor;
    vPos = position;
    vHeight = clamp((position.y - uHeightMin) / max(uHeightRange, 0.001), 0.0, 1.0);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = clamp(uSize * uPixelRatio * (150.0 / max(-mv.z, 0.4)), 1.0, 8.0);
    gl_Position = projectionMatrix * mv;
  }
`;

const FRAG = /* glsl */`
  precision highp float;
  uniform sampler2D uPalette;
  uniform float uMode;
  uniform float uOpacity;
  uniform float uHighlight;
  uniform float uClipOn;
  uniform vec3 uClipN;
  uniform float uClipD;
  varying float vClass;
  varying float vEntity;
  varying vec3 vColor;
  varying float vHeight;
  varying vec3 vPos;

  vec3 ramp(float t) {
    vec3 c0 = vec3(0.06, 0.24, 0.52);
    vec3 c1 = vec3(0.10, 0.62, 0.76);
    vec3 c2 = vec3(0.55, 0.85, 0.55);
    vec3 c3 = vec3(0.98, 0.85, 0.35);
    vec3 c4 = vec3(0.72, 0.18, 0.12);
    if (t < 0.25) return mix(c0, c1, t / 0.25);
    if (t < 0.50) return mix(c1, c2, (t - 0.25) / 0.25);
    if (t < 0.75) return mix(c2, c3, (t - 0.50) / 0.25);
    return mix(c3, c4, (t - 0.75) / 0.25);
  }

  void main() {
    if (uClipOn > 0.5 && dot(vPos, uClipN) > uClipD) discard;
    bool outside = vClass > 9.5;
    vec4 pal = outside ? vec4(0.55, 0.58, 0.62, 1.0)
                       : texture2D(uPalette, vec2((vClass + 0.5) / 10.0, 0.5));
    if (!outside && pal.a < 0.5) discard;

    vec3 c;
    if (uMode < 0.5) {
      c = pal.rgb;
    } else if (uMode < 1.5) {
      c = outside ? vec3(0.55) : vColor;
    } else if (uMode < 2.5) {
      c = outside ? vec3(0.35) : ramp(vHeight);
    } else {
      float tint = 0.72 + 0.55 * fract(sin(vEntity * 12.9898) * 43758.5453);
      c = outside ? vec3(0.5) : pal.rgb * tint;
    }

    float a = uOpacity;
    if (vClass < 0.5) c *= 0.62;          // ghost the pavement so entities pop
    if (vEntity > 0.5 && abs(vEntity - uHighlight) < 0.5) {
      c = vec3(1.0, 1.0, 1.0);   // white: shares no hue with the class palette
      a = 1.0;
    }
    gl_FragColor = vec4(c, a);
  }
`;

const PICK_FRAG = /* glsl */`
  precision highp float;
  uniform sampler2D uPalette;
  uniform float uClipOn;
  uniform vec3 uClipN;
  uniform float uClipD;
  varying float vClass;
  varying float vEntity;
  varying vec3 vColor;
  varying float vHeight;
  varying vec3 vPos;
  void main() {
    if (uClipOn > 0.5 && dot(vPos, uClipN) > uClipD) discard;
    if (vClass < 9.5) {
      vec4 pal = texture2D(uPalette, vec2((vClass + 0.5) / 10.0, 0.5));
      if (pal.a < 0.5) discard;
    }
    float id = vEntity;
    gl_FragColor = vec4(floor(id / 256.0) / 255.0, mod(id, 256.0) / 255.0, 0.0, 1.0);
  }
`;

// ------------------------------------------------------------------- boot
init();

async function init() {
  const [meta, buf] = await Promise.all([
    fetch('./scene/scene.json').then((r) => r.json()),
    fetch('./scene/points.bin').then((r) => r.arrayBuffer()),
  ]);
  S.meta = meta;
  S.entities = meta.entities || [];
  S.classes = meta.classes || [];
  S.topology = meta.topology || [];
  S.classes.forEach((c) => S.visible.add(c.idx));

  buildThree(buf);
  buildUI();
  renderEntityList();
  if (S.entities.length) selectEntity(S.entities[0].id);
  animate();
}

// ------------------------------------------------------------------ three
function buildThree(buf) {
  const meta = S.meta;
  const n = meta.n_points;
  const off = meta.offsets;
  const q = meta.quant;
  const o = meta.origin;
  const mn = meta.bounds.min;
  const mx = meta.bounds.max;
  const cx = (mn[0] + mx[0]) / 2;
  const cy = (mn[1] + mx[1]) / 2;
  const cz = (mn[2] + mx[2]) / 2;

  const p16 = new Uint16Array(buf, off.positions.offset, n * 3);
  const c8 = new Uint8Array(buf, off.colors.offset, n * 3);
  const k8 = new Uint8Array(buf, off.class.offset, n);
  const e16 = new Uint16Array(buf, off.entity.offset, n);

  const pos = new Float32Array(n * 3);
  const cls = new Float32Array(n);
  const ent = new Float32Array(n);
  const b3 = { min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] };
  for (let i = 0; i < n; i++) {
    const x = o[0] + p16[i * 3] * q - cx;
    const y = o[1] + p16[i * 3 + 1] * q - cy;
    const z = o[2] + p16[i * 3 + 2] * q - cz;
    // ENU (x, y, z) -> three.js (x, z, -y): z is up, -y points south
    pos[i * 3] = x;
    pos[i * 3 + 1] = z;
    pos[i * 3 + 2] = -y;
    cls[i] = k8[i];
    ent[i] = e16[i];
    const v = pos[i * 3 + 1];
    if (v < b3.min[1]) b3.min[1] = v;
    if (v > b3.max[1]) b3.max[1] = v;
  }
  b3.min[0] = -((mx[0] - mn[0]) / 2); b3.max[0] = -b3.min[0];
  b3.min[2] = -((mx[1] - mn[1]) / 2); b3.max[2] = -b3.min[2];
  S.bounds3 = b3;

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('aColor', new THREE.BufferAttribute(c8, 3, true));
  geo.setAttribute('aClass', new THREE.BufferAttribute(cls, 1));
  geo.setAttribute('aEntity', new THREE.BufferAttribute(ent, 1));
  geo.computeBoundingSphere();

  const palette = makePaletteTexture();
  const uniforms = {
    uPalette: { value: palette },
    uMode: { value: 0 },
    uOpacity: { value: 1 },
    uHighlight: { value: 0 },
    uSize: { value: 1.4 },
    uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) },
    uHeightMin: { value: b3.min[1] },
    uHeightRange: { value: Math.max(b3.max[1] - b3.min[1], 0.01) },
    uClipOn: { value: 0 },
    uClipN: { value: new THREE.Vector3(1, 0, 0) },
    uClipD: { value: 0 },
  };
  S.mainMat = new THREE.ShaderMaterial({
    uniforms, vertexShader: VERT, fragmentShader: FRAG,
    transparent: true, depthWrite: true,
    blending: THREE.NormalBlending,
  });
  S.pickMat = new THREE.ShaderMaterial({
    uniforms: { ...uniforms, uSize: { value: 5 }, uOpacity: { value: 1 } },
    vertexShader: VERT, fragmentShader: PICK_FRAG,
  });
  S.uniforms = uniforms;
  S.pickMat.uniforms.uPalette = uniforms.uPalette;

  const scene = new THREE.Scene();
  S.points = new THREE.Points(geo, S.mainMat);
  S.points.frustumCulled = false;
  scene.add(S.points);

  const radius = Math.hypot(b3.max[0] - b3.min[0], b3.max[1] - b3.min[1],
    b3.max[2] - b3.min[2]) / 2;
  const grid = new THREE.GridHelper(radius * 2.6, 26, 0x22303d, 0x18222c);
  grid.position.y = b3.min[1] - 0.35;
  grid.material.opacity = 0.55;
  grid.material.transparent = true;
  scene.add(grid);

  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, radius * 40);
  const controls = new OrbitControls(camera, $('#scene'));
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI * 0.495;
  controls.minDistance = radius * 0.12;
  controls.maxDistance = radius * 6;
  camera.position.set(radius * 0.75, radius * 0.82, radius * 0.95);
  controls.target.set(0, 0, 0);
  controls.update();

  const renderer = new THREE.WebGLRenderer({
    canvas: $('#scene'), antialias: true, alpha: true,
    preserveDrawingBuffer: true, powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);

  S.scene = scene;
  S.camera = camera;
  S.controls = controls;
  S.renderer = renderer;
  S.pickRT = new THREE.WebGLRenderTarget(1, 1, { minFilter: THREE.NearestFilter });
  S.radius = radius;

  resize();
  window.addEventListener('resize', resize);
  $('#scene').addEventListener('pointerdown', onPointerDown);
  $('#scene').addEventListener('pointermove', onPointerMove, { passive: true });
  $('#scene').addEventListener('pointerleave', () => { $('#hover').style.display = 'none'; });
}

function makePaletteTexture() {
  const data = new Uint8Array(10 * 4);
  S.classes.forEach((c) => {
    const hex = c.color.replace('#', '');
    data[c.idx * 4] = parseInt(hex.slice(0, 2), 16);
    data[c.idx * 4 + 1] = parseInt(hex.slice(2, 4), 16);
    data[c.idx * 4 + 2] = parseInt(hex.slice(4, 6), 16);
    data[c.idx * 4 + 3] = 255;
  });
  const tex = new THREE.DataTexture(data, 10, 1, THREE.RGBAFormat);
  tex.needsUpdate = true;
  tex.magFilter = THREE.NearestFilter;
  tex.minFilter = THREE.NearestFilter;
  S.paletteData = data;
  S.paletteTex = tex;
  return tex;
}

function syncPalette() {
  S.classes.forEach((c) => {
    S.paletteData[c.idx * 4 + 3] = S.visible.has(c.idx) ? 255 : 0;
  });
  S.paletteTex.needsUpdate = true;
}

function resize() {
  const el = $('#viewport');
  const w = el.clientWidth;
  const h = el.clientHeight;
  S.renderer.setSize(w, h, false);
  S.camera.aspect = w / Math.max(h, 1);
  S.camera.updateProjectionMatrix();
}

// ------------------------------------------------------------------- render
function animate() {
  requestAnimationFrame(animate);
  S.controls.update();
  S.renderer.render(S.scene, S.camera);
  S.frames = (S.frames || 0) + 1;
  const now = performance.now();
  if (!S.fpsStamp) S.fpsStamp = now;
  if (now - S.fpsStamp > 500) {
    S.fps = (S.frames * 1000) / (now - S.fpsStamp);
    S.frames = 0;
    S.fpsStamp = now;
    $('#stFps').textContent = S.fps > 12
      ? `${S.fps.toFixed(0)} fps · ${(S.meta.n_points / 1e3).toFixed(0)}k 点`
      : `${(S.meta.n_points / 1e3).toFixed(0)}k 点 · WebGL2`;
    drawMinimap();
  }
}

// ------------------------------------------------------------------ picking
function offAxis() {
  const { axis, t } = S.clip;
  if (axis === 'off') return null;
  const b = S.bounds3;
  const i = axis === 'x' ? 0 : axis === 'y' ? 1 : 2;
  const n = new THREE.Vector3(i === 0 ? 1 : 0, i === 1 ? 1 : 0, i === 2 ? 1 : 0);
  const d = b.min[i] + t * (b.max[i] - b.min[i]);
  return { n, d };
}

function applyClip() {
  const c = offAxis();
  const u = S.uniforms;
  u.uClipOn.value = c ? 1 : 0;
  if (c) { u.uClipN.value.copy(c.n); u.uClipD.value = c.d; }
  S.pickMat.uniforms.uClipOn.value = u.uClipOn.value;
  if (c) {
    S.pickMat.uniforms.uClipN.value.copy(c.n);
    S.pickMat.uniforms.uClipD.value = c.d;
  }
  $('#clipInfo').textContent = c
    ? `剖切面 ${c.n.x ? 'X' : c.n.y ? 'Y(水平)' : 'Z'} = ${c.d.toFixed(1)} m`
    : '未启用剖切';
}

function pickAt(clientX, clientY) {
  const rect = S.renderer.domElement.getBoundingClientRect();
  const x = Math.floor(clientX - rect.left);
  const y = Math.floor(clientY - rect.top);
  if (x < 0 || y < 0 || x >= rect.width || y >= rect.height) return 0;

  const cam = S.camera;
  const prev = S.points.material;
  cam.setViewOffset(rect.width, rect.height, x, y, 1, 1);
  S.points.material = S.pickMat;
  S.renderer.setRenderTarget(S.pickRT);
  S.renderer.setClearColor(0x000000, 0);
  S.renderer.clear();
  S.renderer.render(S.scene, cam);
  const buf = new Uint8Array(4);
  S.renderer.readRenderTargetPixels(S.pickRT, 0, 0, 1, 1, buf);
  S.renderer.setRenderTarget(null);
  S.points.material = prev;
  cam.clearViewOffset();
  const id = buf[0] * 256 + buf[1];
  return S.entities.some((e) => e.id === id) ? id : 0;
}

function onPointerDown(ev) {
  if (ev.button !== 0) return;
  if (ev.shiftKey) return;
  const id = pickAt(ev.clientX, ev.clientY);
  selectEntity(id);
}

function onPointerMove(ev) {
  const p = toWorldPlan(ev.clientX, ev.clientY);
  $('#stCoords').textContent = `X ${fmt(p[0], 2)}  Y ${fmt(p[1], 2)}`;
  clearTimeout(S.hoverTimer);
  S.hoverTimer = setTimeout(() => {
    const id = pickAt(ev.clientX, ev.clientY);
    const tip = $('#hover');
    if (id && id !== S.selected) {
      const e = S.entities.find((x) => x.id === id);
      tip.textContent = `${e.code} · ${e.name_cn} · ${fmt(e.area_m2, 2)} m²`;
      tip.style.display = 'block';
      tip.style.left = `${ev.clientX}px`;
      tip.style.top = `${ev.clientY}px`;
    } else {
      tip.style.display = 'none';
    }
  }, 90);
}

function toWorldPlan(clientX, clientY) {
  const rect = S.renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1);
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -S.bounds3.min[1]);
  S.raycaster.setFromCamera(ndc, S.camera);
  const hit = new THREE.Vector3();
  if (!S.raycaster.ray.intersectPlane(plane, hit)) return [NaN, NaN];
  const mn = S.meta.bounds.min;
  const mx = S.meta.bounds.max;
  return [(hit.x + (mn[0] + mx[0]) / 2) - 0 * mn[0], -hit.z + (mn[1] + mx[1]) / 2];
}

// --------------------------------------------------------------------- UI
function buildUI() {
  $('#chips').innerHTML = [
    ['点数', S.meta.n_points.toLocaleString()],
    ['实体', S.entities.length],
    ['类别', S.classes.length - 1],
    ['面积', `${fmt(S.meta.stats.reduce((a, s) => a + s.area_m2, 0), 1)} m²`],
    ['关系', S.topology.length],
  ].map(([k, v]) => `<span class="chip">${k}<b>${v}</b></span>`).join('');

  $('#layers').innerHTML = S.classes.map((c) => `
    <div class="layer" data-cls="${c.idx}" title="${c.name_en}">
      <span class="sw" style="background:${c.color}"></span>
      <span class="nm">${c.name_cn}<small>${c.code}</small></span>
      <span class="n">${c.idx === 0 ? '—' : (S.entities.filter((e) => e.cls === c.code).length || 0)}</span>
      <span class="a">${fmt(c.idx === 0 ? S.meta.base_area_m2 : classArea(c.code), 1)} m²</span>
    </div>`).join('');

  $('#layers').addEventListener('click', (ev) => {
    const row = ev.target.closest('.layer');
    if (!row) return;
    const idx = Number(row.dataset.cls);
    if (S.visible.has(idx)) S.visible.delete(idx); else S.visible.add(idx);
    row.classList.toggle('off', !S.visible.has(idx));
    syncPalette();
  });

  document.querySelectorAll('#modes button').forEach((b) => {
    b.addEventListener('click', () => {
      document.querySelectorAll('#modes button').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      S.mode = Number(b.dataset.mode);
      S.uniforms.uMode.value = S.mode;
      $('#legend').style.display = S.mode === 2 ? 'block' : 'none';
      $('#hud').innerHTML = `<span class="tag">${MODE_NAME[S.mode]}</span>`;
    });
  });

  document.querySelectorAll('[data-view]').forEach((b) => {
    b.addEventListener('click', () => {
      document.querySelectorAll('[data-view]').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      setView(b.dataset.view);
    });
  });

  document.querySelectorAll('[data-clip]').forEach((b) => {
    b.addEventListener('click', () => {
      document.querySelectorAll('[data-clip]').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      S.clip.axis = b.dataset.clip;
      applyClip();
    });
  });

  $('#size').addEventListener('input', (e) => {
    S.uniforms.uSize.value = Number(e.target.value);
    S.pickMat.uniforms.uSize.value = Number(e.target.value) * 2.4;
    $('#outSize').value = Number(e.target.value).toFixed(1);
  });
  $('#opa').addEventListener('input', (e) => {
    S.uniforms.uOpacity.value = Number(e.target.value);
    $('#outOpa').value = Number(e.target.value).toFixed(2);
  });
  $('#clip').addEventListener('input', (e) => {
    S.clip.t = Number(e.target.value);
    applyClip();
  });
  $('#btnAll').addEventListener('click', () => {
    S.classes.forEach((c) => S.visible.add(c.idx));
    syncPalette();
    document.querySelectorAll('.layer').forEach((r) => r.classList.remove('off'));
  });
  $('#btnEntitiesOnly').addEventListener('click', () => {
    S.visible = new Set([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    syncPalette();
    document.querySelectorAll('.layer').forEach((r) => {
      r.classList.toggle('off', Number(r.dataset.cls) === 0);
    });
  });
  $('#btnShot').addEventListener('click', () => {
    S.renderer.render(S.scene, S.camera);
    const a = document.createElement('a');
    a.download = `lava-entity-${Date.now()}.png`;
    a.href = S.renderer.domElement.toDataURL('image/png');
    a.click();
  });
  $('#btnSql').addEventListener('click', openSql);
  $('#btnCloseSql').addEventListener('click', () => { $('#modal').hidden = true; });
  $('#btnRunSql').addEventListener('click', runSql);
  $('#search').addEventListener('input', (e) => { S.filter.text = e.target.value.trim(); renderEntityList(); });
  $('#sort').addEventListener('change', (e) => { S.filter.sort = e.target.value; renderEntityList(); });
  $('#legend').innerHTML = `<div>高程</div><div class="grad" style="background:linear-gradient(90deg,#0f3d85,#1a9ec2,#8cd98c,#facF59,#b82e1f)"></div>
    <div class="scale"><span>低</span><span>高</span></div>`;

  applyClip();
  buildClassStats();
  S.uniforms.uMode.value = 0;
}

function classArea(code) {
  return S.entities.filter((e) => e.cls === code).reduce((a, e) => a + (e.area_m2 || 0), 0);
}

function buildClassStats() {
  const rows = S.classes.filter((c) => c.idx > 0).map((c) => {
    const n = S.entities.filter((e) => e.cls === c.code).length;
    const a = classArea(c.code);
    return { c, n, a };
  });
  const max = Math.max(...rows.map((r) => r.a), 1);
  $('#classStats').innerHTML = rows.map(({ c, n, a }) => `
    <div class="statRow"><span>${c.name_cn} <small style="color:#6f8499">${c.code}</small></span>
      <span>${n} 个 · ${fmt(a, 1)} m²</span></div>
    <div class="barWrap"><div class="bar" style="width:${(a / max) * 100}%;background:${c.color}"></div></div>`
  ).join('');
}

function setView(kind) {
  const r = S.radius;
  const t = new THREE.Vector3(0, 0, 0);
  const pos = {
    iso: new THREE.Vector3(r * 0.75, r * 0.82, r * 0.95),
    top: new THREE.Vector3(0.001, r * 1.55, 0.001),
    south: new THREE.Vector3(0, r * 0.18, -r * 1.45),
  }[kind] || new THREE.Vector3(r, r, r);
  flyTo(pos, t);
}

function flyTo(targetPos, targetLook) {
  const cam = S.camera;
  const p0 = cam.position.clone();
  const t0 = S.controls.target.clone();
  const start = performance.now();
  const dur = 620;
  const step = () => {
    const k = Math.min(1, (performance.now() - start) / dur);
    const e = k < 0.5 ? 2 * k * k : 1 - ((-2 * k + 2) ** 2) / 2;
    cam.position.lerpVectors(p0, targetPos, e);
    S.controls.target.lerpVectors(t0, targetLook, e);
    S.controls.update();
    if (k < 1) requestAnimationFrame(step);
  };
  step();
}

function focusEntity(id) {
  const e = S.entities.find((x) => x.id === id);
  if (!e) return;
  const mn = S.meta.bounds.min;
  const mx = S.meta.bounds.max;
  const cx = (mn[0] + mx[0]) / 2;
  const cy = (mn[1] + mx[1]) / 2;
  const cz = (mn[2] + mx[2]) / 2;
  const target = new THREE.Vector3(e.cx - cx, e.cz - cz, -(e.cy - cy));
  const dist = Math.max(14, Math.min(30, Math.max(e.length_m, e.width_m) * 3.4));
  const dir = new THREE.Vector3(0.55, 0.72, 0.62).normalize().multiplyScalar(dist);
  flyTo(target.clone().add(dir), target);
}

// ------------------------------------------------------------- entity list
function filteredEntities() {
  let list = S.entities.slice();
  if (S.filter.cls) list = list.filter((e) => e.cls === S.filter.cls);
  if (S.filter.text) {
    const q = S.filter.text.toLowerCase();
    list = list.filter((e) => `${e.code} ${e.cls} ${e.name_cn} ${e.name_en}`
      .toLowerCase().includes(q));
  }
  const key = { area: (e) => -e.area_m2, depth: (e) => -(e.depth_m || 0), code: (e) => e.code }[S.filter.sort];
  return list.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
}

function renderEntityList() {
  const list = filteredEntities();
  $('#entityCount').textContent = `${list.length} / ${S.entities.length}`;
  $('#entityList').innerHTML = list.map((e) => {
    const color = (S.classes.find((c) => c.code === e.cls) || {}).color || '#888';
    return `<div class="eItem ${e.id === S.selected ? 'sel' : ''}" data-id="${e.id}">
      <span class="sw" style="background:${color}"></span>
      <span class="c">${e.code}<small>${e.name_cn}</small></span>
      <span class="m">${fmt(e.area_m2, 1)} m²</span></div>`;
  }).join('');
}

$('#entityList').addEventListener('click', (ev) => {
  const row = ev.target.closest('.eItem');
  if (!row) return;
  selectEntity(Number(row.dataset.id), true);
});

// ------------------------------------------------------------------ select
function selectEntity(id, fly = false) {
  S.selected = id || 0;
  S.uniforms.uHighlight.value = S.selected;
  document.querySelectorAll('.eItem').forEach((r) => {
    r.classList.toggle('sel', Number(r.dataset.id) === S.selected);
  });
  const e = S.entities.find((x) => x.id === S.selected);
  const box = $('#detail');
  const rel = $('#relations');
  if (!e) {
    $('#detailCode').textContent = '—';
    box.innerHTML = '<p class="empty">在三维视图或下方列表中选择一个实体。</p>';
    rel.innerHTML = '';
    return;
  }
  const cls = S.classes.find((c) => c.code === e.cls) || {};
  $('#detailCode').textContent = e.code;
  const kv = Object.keys(LABELS)
    .filter((k) => e[k] !== null && e[k] !== undefined && k !== 'cx' && k !== 'cy')
    .map((k) => `<dt>${LABELS[k][0]}</dt><dd>${disp(e[k], k === 'n_points' ? 0 : 2)}${LABELS[k][1]}</dd>`)
    .join('');
  box.innerHTML = `
    <div class="title"><span class="sw" style="background:${cls.color}"></span>
      <b>${e.name_cn}</b><small>${e.name_en} · ${e.cls}</small></div>
    <dl class="kv">${kv}</dl>`;
  const arcs = S.topology.filter((t) => t.src_id === e.id || t.dst_id === e.id).slice(0, 14);
  rel.innerHTML = arcs.map((t) => {
    const other = t.src_id === e.id ? t.dst_id : t.src_id;
    const code = t.src_id === e.id ? t.dst_code : t.src_code;
    return `<span class="rel" data-id="${other}"><b>${t.relation_zh}</b> ${code}</span>`;
  }).join('') || '<span class="hint">无拓扑关系</span>';
  if (fly) focusEntity(e.id);
  drawMinimap();
}

$('#relations').addEventListener('click', (ev) => {
  const chip = ev.target.closest('.rel');
  if (!chip) return;
  selectEntity(Number(chip.dataset.id), true);
});

// ----------------------------------------------------------------- minimap
function drawMinimap() {
  if (!S.meta) return;
  const cv = $('#minimap');
  const ctx = cv.getContext('2d');
  const W = cv.width;
  const H = cv.height;
  const mn = S.meta.bounds.min;
  const mx = S.meta.bounds.max;
  const ext = S.meta.layers.extent;
  ctx.fillStyle = '#070b0f';
  ctx.fillRect(0, 0, W, H);
  const img = S.hillshadeImg;
  if (img) ctx.drawImage(img, 0, 0, W, H);
  else {
    ctx.fillStyle = '#16202b';
    ctx.fillRect(0, 0, W, H);
  }

  const toX = (x) => ((x - ext[0]) / (ext[2] - ext[0])) * W;
  const toY = (y) => H - ((y - ext[1]) / (ext[3] - ext[1])) * H;

  S.entities.forEach((e) => {
    const cls = S.classes.find((c) => c.code === e.cls);
    ctx.strokeStyle = e.id === S.selected ? '#ffe066' : (cls ? cls.color : '#888');
    ctx.lineWidth = e.id === S.selected ? 2 : 1;
    ctx.globalAlpha = e.id === S.selected ? 1 : 0.72;
    ctx.strokeRect(toX(e.minx), toY(e.maxy), Math.max(2, toX(e.maxx) - toX(e.minx)),
      Math.max(2, toY(e.miny) - toY(e.maxy)));
  });
  ctx.globalAlpha = 1;

  // camera marker
  const cam = S.camera.position;
  const px = toX(cam.x + (mn[0] + mx[0]) / 2);
  const py = toY(-cam.z + (mn[1] + mx[1]) / 2);
  ctx.fillStyle = '#4ea1ff';
  ctx.beginPath();
  ctx.arc(px, py, 3.4, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = 'rgba(78,161,255,.5)';
  ctx.beginPath();
  ctx.moveTo(px, py);
  ctx.lineTo(toX(0 + (mn[0] + mx[0]) / 2), toY(0 + (mn[1] + mx[1]) / 2));
  ctx.stroke();
}

$('#minimap').addEventListener('click', (ev) => {
  const cv = $('#minimap');
  const rect = cv.getBoundingClientRect();
  const u = (ev.clientX - rect.left) / rect.width;
  const v = 1 - (ev.clientY - rect.top) / rect.height;
  const ext = S.meta.layers.extent;
  const x = ext[0] + u * (ext[2] - ext[0]);
  const y = ext[1] + v * (ext[3] - ext[1]);
  const mn = S.meta.bounds.min;
  const mx = S.meta.bounds.max;
  const p = new THREE.Vector3(x - (mn[0] + mx[0]) / 2, 0, -(y - (mn[1] + mx[1]) / 2));
  const off = S.camera.position.clone().sub(S.controls.target).multiplyScalar(0.6);
  flyTo(p.clone().add(off), p);
});

const hill = new Image();
hill.onload = () => { S.hillshadeImg = hill; drawMinimap(); };
hill.src = './scene/hillshade.png';

// ------------------------------------------------------------- SQL console
const PRESETS = [
  ['各类实体数量与面积',
    "SELECT cls, COUNT(*) AS n, ROUND(SUM(area_m2),2) AS area_m2\nFROM entities GROUP BY cls ORDER BY n DESC"],
  ['最深的 20 个负向实体',
    "SELECT code, cls, ROUND(depth_m,2) AS depth, ROUND(width_depth_ratio,1) AS wd, form\nFROM entities WHERE depth_m > 0.1 ORDER BY depth_m DESC LIMIT 20"],
  ['包含关系',
    "SELECT src_code, relation_zh, dst_code FROM relations WHERE relation='contains' LIMIT 30"],
  ['分类体系的几何判据',
    "SELECT cls, name_cn, evidence FROM classes"],
  ['按数据质量筛查',
    "SELECT code, cls, quality, valid_fraction, gap_fraction\nFROM entities ORDER BY valid_fraction ASC LIMIT 15"],
];

function openSql() {
  $('#modal').hidden = false;
  if (!$('#presets').innerHTML) {
    $('#presets').innerHTML = PRESETS.map((p, i) => `<button data-i="${i}">${p[0]}</button>`).join('');
    $('#presets').addEventListener('click', (ev) => {
      const b = ev.target.closest('button');
      if (!b) return;
      $('#sqlText').value = PRESETS[Number(b.dataset.i)][1];
      runSql();
    });
    $('#sqlText').value = PRESETS[0][1];
  }
}

async function runSql() {
  const q = $('#sqlText').value.trim();
  $('#sqlStatus').textContent = '执行中…';
  try {
    const res = await fetch(`/api/sql?q=${encodeURIComponent(q)}`);
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    const rows = data.rows || [];
    if (!rows.length) { $('#sqlResult').innerHTML = '<p class="hint">查询结果为空。</p>'; }
    else {
      const cols = Object.keys(rows[0]);
      $('#sqlResult').innerHTML = `<table class="sql"><thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead>
        <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${r[c] === null ? '—' : r[c]}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    }
    $('#sqlStatus').textContent = `${rows.length} 行`;
  } catch (err) {
    $('#sqlStatus').textContent = `错误: ${err.message}`;
  }
}

// keyboard shortcuts
window.addEventListener('keydown', (ev) => {
  if (ev.target.tagName === 'INPUT' || ev.target.tagName === 'TEXTAREA') return;
  if (ev.key === '1') setView('iso');
  if (ev.key === '2') setView('top');
  if (ev.key === '3') setView('south');
  if (ev.key === 'Escape') { selectEntity(0); $('#modal').hidden = true; }
});

// Small automation hook: lets the demo scripts (and curious users) drive the
// viewer from the console or from Chrome DevTools Protocol.
window.lava = {
  state: S, selectEntity, setView, focusEntity, applyClip,
  clip(axis, t = 0.55) { S.clip.axis = axis; S.clip.t = t; applyClip(); },
  mode(m) {
    S.mode = m;
    S.uniforms.uMode.value = m;
    $('#legend').style.display = m === 2 ? 'block' : 'none';
  },
};

