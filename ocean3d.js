// Live 3D sea for the bridge scene, rendered with Three.js.
//
// A real wave surface (Gerstner waves: crests sharpen, troughs widen, the water moves in circles) seen from a
// boat 2.4 m above the sea. Small ripples are added per pixel and fade out with distance like a camera sees them.
// The sea reflects the picture above the waterline (bridge, city lights, laser text) through each wave's slope,
// so the lights break up into moving glitter and long streaks, and the green laser shimmers on the water.
//
// The game calls window.OCEAN3D.render(...) every frame and draws the returned canvas under the waterline.
// If Three.js can't load (no internet), OCEAN3D stays undefined and the game keeps its older water.

const THREE = await import('https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.min.js');

const F = 1150;          // focal length in px (same as the game's perspective)
const HC = 2.4;          // camera height above the water (m)

const canvas = document.createElement('canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setClearColor(0x000000, 0);
try { const g = renderer.getContext(), ext = g.getExtension('WEBGL_debug_renderer_info'); window.OCEAN3D_GPU = ext ? g.getParameter(ext.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER); } catch (_) {}

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.3, 4000);
camera.position.set(0, HC, 0);
camera.lookAt(0, HC, -1);

// --- a grid that is dense near the boat and sparse far away (about even on screen) ---
function makeGrid(cols, rows, near, far, halfFov) {
  const pos = new Float32Array(cols * rows * 3);
  let p = 0;
  for (let j = 0; j < rows; j++) {
    const z = -near * Math.pow(far / near, j / (rows - 1));
    const half = -z * Math.tan(halfFov) * 1.35 + 6;
    for (let i = 0; i < cols; i++) {
      pos[p++] = (i / (cols - 1) * 2 - 1) * half;
      pos[p++] = 0;
      pos[p++] = z;
    }
  }
  const idx = [];
  for (let j = 0; j < rows - 1; j++) for (let i = 0; i < cols - 1; i++) {
    const a = j * cols + i, b = a + 1, c = a + cols, d = c + 1;
    idx.push(a, b, c, b, d, c);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setIndex(idx);
  return g;
}

// Gerstner waves: wavelength (m), direction (deg, 0 = straight at the camera), steepness
// long-crested swell, as on the Bosphorus at night: broad, slow, crests running across the view
const WAVES = [
  [15.0, 4, 1.0], [10.2, -12, 1.0], [7.1, 16, 1.0], [4.9, -6, 1.0], [3.4, 21, 1.0], [2.4, -17, 1.0],
];
const waveU = WAVES.map(([L, deg, q], i) => {
  const a = (deg + 90) * Math.PI / 180;
  return new THREE.Vector4(Math.cos(a), Math.sin(a), L, q);
});

const vertexShader = `
uniform float uT, uAmp, uSharp;
uniform vec4 uWv[${WAVES.length}];
varying vec3 vPos;
varying vec3 vN;
varying float vFoam;
void main() {
  vec3 p = position;
  vec2 xz = position.xz;
  float dist = length(xz);
  vec3 n = vec3(0.0, 1.0, 0.0);
  float jac = 1.0;
  for (int i = 0; i < ${WAVES.length}; i++) {
    vec2 d = normalize(uWv[i].xy);
    float L = uWv[i].z, k = 6.2832 / L, w = sqrt(9.81 * k);
    float fade = clamp(1.4 - dist / (L * 7.0), 0.0, 1.0);     // the grid gets coarser with distance: far waves live in the pixel ripples instead
    float A = 0.0045 * L * uAmp * fade;                       // gentle open-water chop, ~10-25 cm (x weather)
    // sharpness: all waves together never fold over (sum of Q*k*A stays below 0.55)
    float Q = 0.45 * uSharp / (k * max(0.0045 * L * uAmp, 0.0001) * ${WAVES.length}.0);
    float th = k * dot(d, xz) - w * uT + float(i) * 1.7;
    float c = cos(th), s = sin(th);
    p.x += Q * A * d.x * c;
    p.z += Q * A * d.y * c;
    p.y += A * s;
    n.x -= d.x * k * A * c;
    n.z -= d.y * k * A * c;
    n.y -= Q * k * A * s;
    jac -= Q * k * A * s;
  }
  vPos = p;
  vN = n;
  vFoam = jac;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}`;

const fragmentShader = `
precision highp float;
uniform sampler2D uTex;
uniform float uT, uAmp, uWy, uTop, uTH, uW, uH, uWaterH, uRS, uRough;
uniform vec3 uLaser;
uniform float uLaserX0, uLaserX1, uLaserA;
uniform float uWind, uRain, uSnow, uFog, uFlash, uWDir;   // weather
uniform float uRip, uFar, uFarK, uShine, uFoamK, uEdge, uHaze, uDirA;   // panel settings
varying vec3 vPos;
varying vec3 vN;
varying float vFoam;
float hash(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
float hash2(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash2(i), hash2(i + vec2(1, 0)), f.x), mix(hash2(i + vec2(0, 1)), hash2(i + vec2(1, 1)), f.x), f.y);
}
float fh(vec2 q, vec2 dr) {   // height of the far wavelets (crests across the view)
  return noise(q + dr) * 0.6 + noise(q * vec2(2.3, 1.9) + vec2(5.2, 1.3) + dr * 1.6) * 0.4;
}
vec3 sampleSky(float sx, float sy) {
  return texture2D(uTex, vec2(clamp(sx, 1.0, uW - 1.0) / uW, (clamp(sy, uTop + 1.0, uWy - 3.0) - uTop) / uTH)).rgb;
}
void main() {
  vec3 V = normalize(vPos - cameraPosition);
  float Z = max(-vPos.z, 0.5);
  float foot = Z * Z / (${F.toFixed(1)} * ${HC.toFixed(2)});       // metres per pixel at this distance
  // small ripples on top of the big waves, fading where the camera can't resolve them
  vec2 P = vPos.xz;
  vec2 grad = vec2(0.0);
  float lost = 0.0;
  for (int i = 0; i < 16; i++) {
    float fi = float(i);
    float L = 1.8 * uRip * pow(0.78, fi);
    float ang = 1.5708 + uDirA + uWDir * 0.5 + (hash(fi + 3.1) - 0.5) * (0.9 + 0.6 * step(8.0, fi));   // ripples follow the wind, the small ones go every way
    vec2 dir = vec2(cos(ang), sin(ang));
    float k = 6.2832 / L, w = sqrt(9.81 * k);
    float s = 0.055 * uAmp * uRough * (1.0 + uWind * 0.55) * (i < 9 ? 1.0 : 0.8);    // ripple steepness: wind makes the water choppy
    float vis = smoothstep(2.4, 0.6, foot / L);
    float ph = k * dot(dir, P) - w * uT + hash(fi) * 6.2832;
    grad += dir * s * cos(ph) * vis;
    lost += 0.5 * s * s * (1.0 - vis);
  }
  // cat's-paw gusts: patches of rougher water drifting over the sea
  float gust = noise(P * 0.045 + vec2(uT * 0.05, -uT * 0.11)) * 0.9 + noise(P * 0.11 - vec2(uT * 0.08, uT * 0.04)) * 0.5;
  grad *= (0.55 + gust * 0.6 * uRough * (1.0 + uWind * 0.6));
  // far water: there the waves are smaller than a pixel, yet a camera still sees the surface broken into thin
  // wavelets, crests across the view, squeezed by perspective all the way to the shore. They live in perspective
  // space (rows of equal depth ratio), so the far sea never turns into a flat mirror under the horizon.
  float fw = smoothstep(0.03, 0.35, foot) * uFar;
  if (fw > 0.001) {
    float K = 9.0 * uFarK;
    vec2 q = vec2(vPos.x / ${HC.toFixed(2)} * K * 0.16, log(Z) * K);
    vec2 dr = vec2(uT * 0.22 + uDirA * 3.0, -uT * 1.05);
    float e = 0.15, h0 = fh(q, dr);
    vec2 g = vec2(fh(q + vec2(e, 0.0), dr) - h0, fh(q + vec2(0.0, e), dr) - h0) / e;
    grad += vec2(g.x * 0.35, g.y) * 0.045 * fw * max(uAmp, 0.3) * (0.6 + 0.5 * uRough) * (1.0 + uWind * 0.4);
    lost *= 1.0 - 0.6 * min(fw, 1.0);       // they break the lights into dashes instead of soft smears
  }
  // rain: every drop makes a little ring that spreads and fades (two sizes of cells so it never looks like a grid)
  if (uRain > 0.01) {
    for (int l = 0; l < 3; l++) {
      float sc = 3.2 + float(l) * 2.3;
      vec2 q = P * sc + float(l) * 17.3;
      vec2 cell = floor(q), f = fract(q) - 0.5;
      float h = hash2(cell + float(l) * 7.1);
      vec2 cen = (vec2(hash2(cell + 3.7), hash2(cell + 9.2)) - 0.5) * 0.6;
      float ph = fract(uT * (1.1 + h * 0.6) + h * 7.0);
      float alive = step(h, 0.35 + 0.6 * uRain);
      vec2 d = f - cen; float r = length(d);
      float rr = ph * 0.45;
      float e = (r - rr) * 26.0;
      float ring = exp(-e * e) * (1.0 - ph) * alive;
      grad += (r > 0.001 ? d / r : vec2(0.0)) * ring * 0.55 * uRain * smoothstep(60.0, 6.0, Z);
    }
    grad += (vec2(noise(P * 9.0 + uT * 3.0), noise(P * 9.0 - uT * 3.0)) - 0.5) * 0.035 * uRain;
    lost += 0.004 * uRain;
  }
  vec3 N = normalize(vec3(vN.x - grad.x, vN.y, vN.z - grad.y));
  vec3 R = reflect(V, N);
  float up = smoothstep(-0.004, 0.02, R.y);            // a ray reflected down hits the next wave: dark, not the waterline
  R.y = max(R.y, 0.006);
  float sx = uW * 0.5 + ${F.toFixed(1)} * R.x / -R.z;
  float sy = uWy - ${F.toFixed(1)} * R.y / -R.z;
  // far away the tiny waves still smear lights into long vertical streaks
  // ...which is why every light hangs a long column of broken dashes below it
  // real night water never shows sharp dots: each light melts into a soft column that breathes with the waves
  float spread = 9.0 + sqrt(lost) * ${F.toFixed(1)} * 0.9 + (1.0 - up) * 10.0;
  float side = 2.5 + 3.0 * (1.0 - smoothstep(0.0, 200.0, Z));
  vec3 col = vec3(0.0); float ws = 0.0;
  for (int j = -4; j <= 4; j++) {
    float fj = float(j), wt = exp(-fj * fj * 0.14);
    col += sampleSky(sx - side, sy + fj * spread * 0.45) * wt;
    col += sampleSky(sx + side, sy + fj * spread * 0.45) * wt; ws += 2.0 * wt;
  }
  col /= ws;
  float cosi = max(dot(N, -V), 0.0);
  float fres = 0.02 + 0.98 * pow(1.0 - cosi, 5.0);
  vec3 deep = vec3(0.006, 0.017, 0.024);
  float refl = clamp(0.38 + fres * 0.95, 0.0, 1.0) * (0.25 + 0.75 * up) * uShine;
  // the whole surface catches the glow of the bridge and the city: each little facet that tilts toward it shines
  vec3 amb = (sampleSky(uW * 0.2, uWy - 60.0) + sampleSky(uW * 0.5, uWy - 140.0) + sampleSky(uW * 0.8, uWy - 60.0) + sampleSky(uW * 0.5, uWy - 380.0)) * 0.25;
  vec3 Nb = normalize(vec3(vN.x - grad.x * 0.25, vN.y, vN.z - grad.y * 0.25));   // the big wave shapes (fine ripples would only add grain)
  float facet = pow(clamp(0.45 + (Nb.x * 2.2 + Nb.z * 3.2), 0.0, 1.0), 2.5);
  vec3 c = deep + col * refl + amb * (0.05 + 0.32 * facet * (0.4 + uRough * 0.3 + uWind * 0.25)) * smoothstep(0.0, 80.0, Z + 40.0);
  c += vec3(0.75, 0.8, 1.0) * uFlash * (0.25 + 1.4 * refl * up);     // lightning lights the whole sea
  c += pow(max(col - 0.35, 0.0), vec3(1.6)) * 0.9 * refl;        // lights glitter on the crests
  // the laser lights the water under it: green shimmer on the ripples facing the boat
  vec2 fc = gl_FragCoord.xy / uRS;
  float screenY = uWy + (uWaterH - fc.y);
  float lx = smoothstep(uLaserX0 - 90.0, uLaserX0 + 40.0, fc.x) * (1.0 - smoothstep(uLaserX1 - 40.0, uLaserX1 + 90.0, fc.x));
  float sp = noise(P * vec2(2.2, 5.5) + vec2(0.0, uT * 1.6)) * noise(P * vec2(4.1, 1.7) - vec2(uT * 0.7, 0.0));
  float glint = pow(sp, 5.0) * 6.0;
  float nearFade = 1.0 - smoothstep(0.0, uWaterH, screenY - uWy) * 0.75;
  c += uLaser * min(uLaserA, 1.2) * lx * (0.015 + 0.18 * glint * (0.3 + fres)) * nearFade;
  // whitecaps where the wave folds over (only near, at night barely visible)
  float foam = smoothstep(0.62 + uWind * 0.12, 0.42, vFoam) * smoothstep(90.0 + uWind * 120.0, 8.0, Z) * (0.4 + 0.6 * noise(P * 2.5 + uT * 0.4));
  // wind: white streaks of foam lying along the wind, and white horses breaking on the crests
  vec2 wd = vec2(sin(uWDir * 0.5), -cos(uWDir * 0.5));
  vec2 wq = vec2(dot(P, vec2(wd.y, -wd.x)) * 1.6, dot(P, wd) * 0.18);
  float streak = smoothstep(0.62, 0.9, noise(wq + vec2(0.0, uT * 0.3)) * noise(wq * 2.3 + 5.0)) * smoothstep(1.2, 2.6, uWind);
  float caps = smoothstep(0.55, 0.85, noise(P * 0.7 - uT * 0.25) * 0.6 + (1.0 - vFoam) * 0.9) * smoothstep(0.8, 2.2, uWind) * smoothstep(140.0, 10.0, Z);
  foam = clamp(foam + streak * 0.7 + caps, 0.0, 1.0);
  vec3 foamCol = vec3(0.13, 0.15, 0.17) + amb * 0.9 + col * 0.35 + uFlash * 0.6;
  c = mix(c, foamCol, clamp(foam * uFoamK, 0.0, 1.0) * (0.55 + 0.25 * smoothstep(1.0, 2.5, uWind)));
  // snow: flakes landing on the water vanish as tiny short-lived specks
  if (uSnow > 0.01) { float sp2 = step(0.985 - uSnow * 0.01, hash2(floor(P * 14.0) + floor(uT * 3.0))) * smoothstep(30.0, 4.0, Z); c += sp2 * 0.25 * uSnow; }
  c *= 1.0 - 0.3 * smoothstep(0.0, 1.0, (screenY - uWy) / uWaterH);   // the water right under the camera is darker
  // fog / rain haze: the far sea fades into the lit mist
  float fogF = (1.0 - exp(-Z * (uFog * 0.03 + uRain * 0.003 + uSnow * 0.006))) * (0.45 + 0.5 * uFog) * uHaze;
  c = mix(c, amb * 1.1 + vec3(0.03, 0.035, 0.04), clamp(fogF, 0.0, 0.92));
  float edge = smoothstep(0.0, max(uEdge, 0.5), screenY - uWy);       // melt into the real far water at the shore
  gl_FragColor = vec4(c, edge);
}`;

const tex = new THREE.CanvasTexture(document.createElement('canvas'));
tex.minFilter = THREE.LinearFilter; tex.magFilter = THREE.LinearFilter; tex.generateMipmaps = false;
tex.colorSpace = THREE.NoColorSpace;
const mat = new THREE.ShaderMaterial({
  vertexShader, fragmentShader,
  uniforms: {
    uTex: { value: tex }, uT: { value: 0 }, uAmp: { value: 1 }, uW: { value: 1080 }, uWv: { value: waveU },
    uWy: { value: 1300 }, uTop: { value: 0 }, uTH: { value: 1 }, uH: { value: 1920 }, uWaterH: { value: 600 },
    uLaser: { value: new THREE.Vector3(0.24, 1, 0.42) }, uLaserX0: { value: 0 }, uLaserX1: { value: 0 }, uLaserA: { value: 0 }, uRS: { value: 1 }, uRough: { value: 1 },
    uWind: { value: 0 }, uRain: { value: 0 }, uSnow: { value: 0 }, uFog: { value: 0 }, uFlash: { value: 0 }, uWDir: { value: 0 },
    uSharp: { value: 1 }, uRip: { value: 1 }, uFar: { value: 1 }, uFarK: { value: 1 }, uShine: { value: 1 }, uFoamK: { value: 1 },
    uEdge: { value: 10 }, uHaze: { value: 1 }, uDirA: { value: 0 },
  },
  transparent: true, depthWrite: true, side: THREE.DoubleSide,
});


let mesh = null, gridKey = '';
const clock = { t: 0, last: null };   // the waves' own time: the speed setting stretches it
const src = document.createElement('canvas');
const sctx = src.getContext('2d');
tex.image = src;

function hexToVec(h) {
  const n = parseInt(String(h || '#3dff6a').slice(1), 16);
  return new THREE.Vector3((n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255);
}

window.OCEAN3D = {
  // scene: the game's main canvas. Returns a canvas W x (H - wy) to draw at y = wy.
  render(scn, { W, H, wy, t, amp, laser, laserX0, laserX1, laserA, rough, scale, wx, opt }) {
    wy = Math.round(wy);
    const h = H - wy;
    if (h < 8) return null;
    const rs = scale || 1, cw = Math.round(W * rs), chh = Math.round(h * rs);
    if (canvas.width !== cw || canvas.height !== chh) renderer.setSize(cw, chh, false);
    // the full virtual frame is centred on the horizon, this canvas is the part below it
    const FH = 2 * Math.max(wy, h);
    const fov = 2 * Math.atan(FH / 2 / F) * 180 / Math.PI;
    camera.fov = fov; camera.aspect = W / FH;
    camera.setViewOffset(W, FH, 0, FH / 2, W, h);
    camera.updateProjectionMatrix();
    const key = W + 'x' + FH;
    if (key !== gridKey) {
      gridKey = key;
      if (mesh) { scene.remove(mesh); mesh.geometry.dispose(); }
      mesh = new THREE.Mesh(makeGrid(300, 320, 0.8, 2600, Math.atan(W / 2 / F)), mat);
      mesh.frustumCulled = false;
      scene.add(mesh);
    }
    // only the part of the picture the sea can reflect gets uploaded
    const top = Math.max(0, wy - h - 260), th = wy - top;
    const sw = W >> 1, sh = Math.max(2, th >> 1);
    if (src.width !== sw || src.height !== sh) { src.width = sw; src.height = sh; }
    sctx.drawImage(scn, 0, top, W, th, 0, 0, sw, sh);
    tex.needsUpdate = true;
    const u = mat.uniforms;
    const O = opt || {};
    const dt = clock.last == null ? 0 : Math.min(0.1, Math.max(0, t - clock.last));
    clock.last = t; clock.t = (clock.t + dt * (O.spd == null ? 1 : O.spd)) % 3600;
    const len = O.len || 1, dirA = (O.dir || 0) * Math.PI / 180;
    WAVES.forEach(([L, deg], i) => { const a = (deg + 90) * Math.PI / 180 + dirA; waveU[i].set(Math.cos(a), Math.sin(a), L * len, 1); });
    u.uSharp.value = O.sharp == null ? 1 : O.sharp; u.uRip.value = O.rip || 1; u.uFar.value = O.far == null ? 1 : O.far;
    u.uFarK.value = O.farK || 1; u.uShine.value = O.shine == null ? 1 : O.shine; u.uFoamK.value = O.foam == null ? 1 : O.foam;
    u.uEdge.value = O.edge == null ? 10 : O.edge; u.uHaze.value = O.haze == null ? 1 : O.haze; u.uDirA.value = dirA;
    u.uT.value = clock.t; u.uAmp.value = Math.max(0.05, amp); u.uRS.value = rs; u.uRough.value = rough == null ? 1 : rough;
    u.uWy.value = wy; u.uTop.value = top; u.uTH.value = th; u.uW.value = W; u.uH.value = H; u.uWaterH.value = h;
    const X = wx || {};
    u.uWind.value = X.wind || 0; u.uRain.value = X.rain || 0; u.uSnow.value = X.snow || 0; u.uFog.value = X.fog || 0; u.uFlash.value = X.flash || 0; u.uWDir.value = X.dir || 0;
    u.uLaser.value = hexToVec(laser); u.uLaserX0.value = laserX0 || 0; u.uLaserX1.value = laserX1 || 0; u.uLaserA.value = laserA || 0;
    renderer.render(scene, camera);
    return canvas;
  },
};
