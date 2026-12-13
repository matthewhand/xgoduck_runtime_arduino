import * as THREE from 'three';
import {OrbitControls} from './vendor/three/OrbitControls.js';
import {setShellSkin} from './skin-preview.mjs';

const palette = {shell:0xf5d76c, joint:0x506777, bill:0xf88735, dark:0x293644, green:0x21bda5,
  ivory:0xfff4d5, gold:0xf1aa48, steel:0x97b6c5, scale:0x92d6cd, lens:0x22607e};
const fixed = new Set(['body','feet','skates','stock','receiver','rails','teeth','tusks','mask','beard','arms']);

function model(meta, data) {
  if (meta.bytes !== data.byteLength) throw new Error('The preview is incomplete');
  const root = new THREE.Group(), assembly = new THREE.Group();
  const parts = [], hinges = {};
  root.add(assembly);
  function chain(parent, key, positions) {
    let previous = new THREE.Vector3();
    positions.forEach((xyz, i) => {
      const name = key === 'jaw' ? key : key + (i + 1);
      const hinge = hinges[name] = new THREE.Group();
      hinge.userData.neutral = new THREE.Vector3(...xyz);
      hinge.position.copy(hinge.userData.neutral).sub(previous);
      previous = hinge.userData.neutral;
      parent.add(hinge);
      parent = hinge;
    });
  }
  chain(root, 'jaw', [meta.pivots.jaw]);
  chain(assembly, 'short', meta.pivots.short);
  chain(assembly, 'curve', meta.pivots.curve);
  for (const m of meta.meshes) {
    const raw = new Int16Array(data, m.offset, 3*m.count);
    const indices = new Uint16Array(data, m.offset+6*m.count, m.indices);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(raw, n => n/100), 3));
    geometry.setIndex(new THREE.BufferAttribute(indices, 1));
    geometry.computeVertexNormals();
    const material = new THREE.MeshStandardMaterial({color:palette[m.color], roughness:.64,
      metalness:m.color === 'steel' ? .64 : .08, side:THREE.DoubleSide});
    const mesh = new THREE.Mesh(geometry, material);
    mesh.userData.meshName = m.skin;
    mesh.name = m.group;
    if (m.hinge) {
      const parent = hinges[m.hinge];
      mesh.position.copy(parent.userData.neutral).negate();
      parent.add(mesh);
    } else (fixed.has(m.group) ? root : assembly).add(mesh);
    parts.push(mesh);
  }
  return {root, assembly, parts, hinges};
}

function stage(scene) {
  scene.add(new THREE.HemisphereLight(0xf1fcff, 0x736657, 1.65));
  for (const [color, intensity, x, y, z] of [[0xfff3d8,2.3,3,5,4],[0x9bdcff,2.6,-2,3,-3],[0xbfffe5,1.3,1,1,-4]]) {
    const light = new THREE.DirectionalLight(color, intensity);
    light.position.set(x,y,z);
    scene.add(light);
  }
  const base = new THREE.Group();
  const pad = new THREE.Mesh(new THREE.CylinderGeometry(123,128,7,96),
    new THREE.MeshStandardMaterial({color:0x203c46, roughness:.92}));
  pad.position.y = -4;
  base.add(pad);
  for (const radius of [92,117]) {
    const ring = new THREE.Mesh(new THREE.RingGeometry(radius,radius+.65,96),
      new THREE.MeshBasicMaterial({color:0x5c9b9e}));
    ring.rotation.x = -Math.PI/2;
    base.add(ring);
  }
  base.position.z = 55;
  scene.add(base);
  return base;
}

export async function turntable(element) {
  const path = name => new URL(name, import.meta.url);
  const [json, bin] = await Promise.all([fetch(path('v5-parts.json')), fetch(path('v5-parts.bin'))]);
  if (!json.ok || !bin.ok) throw new Error('Missing CAD preview');
  const {root, assembly, parts, hinges} = model(await json.json(), await bin.arrayBuffer());
  const skinMeshes = parts.filter(mesh => mesh.userData.meshName);
  const scene = new THREE.Scene(), base = stage(scene);
  scene.add(root);
  const renderer = new THREE.WebGPURenderer({antialias:true, alpha:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));
  await renderer.init();
  renderer.setClearColor(0x000000, 0);
  element.append(renderer.domElement);
  document.getElementById('renderer').textContent = renderer.backend.isWebGPUBackend ? 'WebGPU' : 'WebGL 2';
  const camera = new THREE.PerspectiveCamera(32, 1, 1, 3000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = false;
  controls.minDistance = 95;
  controls.maxDistance = 1800;
  controls.autoRotateSpeed = .95;
  controls.maxPolarAngle = Math.PI * .88;
  let moving = !matchMedia('(prefers-reduced-motion: reduce)').matches;
  let spinning = true, current, clock = 0, last = 0, home = 'all', dirty = true;
  const orbit = document.getElementById('orbit');
  const lift = document.getElementById('lift');
  let liftTarget = 0;
  const mark = () => { dirty = true; };
  function view(which) {
    home = which;
    const detail = which === 'front' || which === 'rear';
    const target = which === 'front' ? [0,131,123] : which === 'rear' ? [0,13,-10] : [0,22,27];
    const direction = {all:[1,.31,.71], front:[.46,-.09,1], rear:[.55,.29,-1], side:[1,.16,.03]}[which];
    const width = current?.config.back === 'curve' || current?.config.mouth === 'tusks' ? 425 : 360;
    const diameter = detail ? (which === 'front' ? 176 : 270) : Math.max(417, width / camera.aspect);
    const distance = (detail ? diameter / Math.min(1,camera.aspect) : diameter) / (2*Math.tan(THREE.MathUtils.degToRad(16)));
    controls.target.set(...target);
    camera.position.set(...direction).setLength(distance).add(controls.target);
    controls.autoRotate = false;
    controls.update();
    mark();
  }
  const resize = new ResizeObserver(() => {
    const w = element.clientWidth, h = element.clientHeight;
    if (!(h && w)) return;
    renderer.setSize(w,h,false);
    camera.aspect = w/h;
    camera.updateProjectionMatrix();
    view(home);
  });
  resize.observe(element);
  controls.addEventListener('start', () => { spinning = false; });
  controls.addEventListener('change', mark);
  const repaint = () => { orbit.textContent = moving ? 'Pause' : 'Play'; };
  repaint();
  orbit.onclick = () => { moving = !moving; spinning = moving; repaint(); mark(); };
  for (const button of document.querySelectorAll('[data-view]')) {
    button.onclick = () => { spinning = button.dataset.view === 'all'; view(button.dataset.view); };
  }
  lift.onclick = () => {
    liftTarget = liftTarget ? 0 : 76;
    lift.setAttribute('aria-pressed', String(Boolean(liftTarget)));
    spinning = false;
    view(liftTarget ? 'side' : 'all');
  };

  renderer.setAnimationLoop(now => {
    if (!current || document.hidden) return;
    const dt = Math.max(0, Math.min(.08, (now - last) / 1000));
    const sliding = Math.abs(assembly.position.y - liftTarget) > .01;
    if ((!dirty && !moving && !sliding) || (dt < .029 && !dirty)) return;
    last = now;
    if (moving) clock += dt;
    controls.autoRotate = moving && spinning;
    controls.update(dt);
    const wave = clock * 2.1;
    hinges.jaw.rotation.x = current.config.beard ? 0 : .20 + .18*Math.sin(wave);
    hinges.short1.rotation.x = .18*Math.sin(wave);
    hinges.short2.rotation.y = .22*Math.sin(wave-1.1);
    hinges.curve1.rotation.x = .11*Math.sin(wave);
    hinges.curve2.rotation.y = .19*Math.sin(wave-.4);
    hinges.curve3.rotation.y = .19*Math.sin(wave-1.2);
    assembly.position.y = moving && sliding ? THREE.MathUtils.damp(assembly.position.y, liftTarget, 7, dt) : liftTarget;
    renderer.render(scene,camera);
    dirty = false;
  });

  return plan => {
    const changed = current?.config.back !== plan.config.back;
    const reachChanged = (current?.config.mouth === 'tusks') !== (plan.config.mouth === 'tusks');
    current = plan;
    for (const mesh of parts) mesh.visible = plan.groups.has(mesh.name);
    setShellSkin(skinMeshes, null, plan.config.skin);
    const feet = parts.filter(p => p.visible && ['feet','skates'].includes(p.name));
    base.position.y = Math.min(...feet.map(p => new THREE.Box3().setFromObject(p).min.y));
    lift.disabled = ['stock','rails'].includes(plan.config.back);
    liftTarget = 0;
    lift.setAttribute('aria-pressed','false');
    if (changed) view('all');
    else if (reachChanged && ['all', 'side'].includes(home)) view(home);
    mark();
  };
}
