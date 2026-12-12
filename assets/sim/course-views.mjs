import * as THREE from 'three';

export class CourseViews {
  constructor(scene, button, webgpu) {
    this.button = button;
    this.label = button.querySelector('span');
    this.webgpu = webgpu;
    this.insets = new ResizeObserver(([entry]) => {
      const {width, height} = entry.contentRect;
      if (width && height) this.sizeInset(width, height);
    });
    this.overview = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 40);
    this.overview.up.set(0, 0, 1);
    this.overview.layers.enable(7);
    this.close = new THREE.PerspectiveCamera();
    this.marker = new THREE.Mesh(new THREE.RingGeometry(.094, .118, 32),
      new THREE.MeshBasicMaterial({color:'#a1efd0', depthTest:false}));
    this.marker.layers.set(7);
    this.marker.renderOrder = 10;
    this.marker.visible = false;
    scene.add(this.marker);
    this.wideMain = false;
    button.addEventListener('click', () => {
      this.wideMain = !this.wideMain;
      this.updateLabel();
    });
  }

  updateLabel() {
    const name = this.wideMain ? 'Duck close-up' : 'Course view';
    this.label.textContent = name;
    this.button.setAttribute('aria-label', `Make ${name.toLowerCase()} full size`);
    this.button.title = this.button.getAttribute('aria-label');
    this.button.parentElement.classList.toggle('course-wide', this.wideMain);
  }

  sizeInset(width, height) {
    this.aspect = width / height;
    this.small?.setSize(width, height, false);
  }

  setResult(result) {
    if (result === this.result) return;
    const obstacles = result?.skate?.terrain?.obstacles;
    if (!this.result || !result) this.wideMain = false;
    this.result = result;
    if (!obstacles?.length) {
      this.button.hidden = true;
      this.marker.visible = false;
      this.button.parentElement.classList.remove('course-wide');
      return;
    }
    const bounds = new THREE.Box3();
    for (const {root} of result.trace) {
      bounds.expandByPoint(new THREE.Vector3(root[0], root[1], root[2] + .17));
    }
    for (const {center_m, size_m} of obstacles) {
      const center = new THREE.Vector3(...center_m);
      const half = new THREE.Vector3(...size_m).multiplyScalar(.5);
      bounds.expandByPoint(center.clone().sub(half));
      bounds.expandByPoint(center.add(half));
    }
    bounds.expandByScalar(.2);
    const target = bounds.getCenter(new THREE.Vector3());
    const camera = this.overview;
    camera.position.copy(target).add(new THREE.Vector3(-.7, -4.5, 8));
    camera.lookAt(target);
    camera.updateMatrixWorld();
    const point = new THREE.Vector3();
    this.halfWidth = this.halfHeight = 0;
    for (const x of [bounds.min.x, bounds.max.x]) {
      for (const y of [bounds.min.y, bounds.max.y]) {
        for (const z of [bounds.min.z, bounds.max.z]) {
          point.set(x, y, z).applyMatrix4(camera.matrixWorldInverse);
          this.halfWidth = Math.max(this.halfWidth, Math.abs(point.x));
          this.halfHeight = Math.max(this.halfHeight, Math.abs(point.y));
        }
      }
    }
    this.marker.visible = true;
    this.updateLabel();
    if (this.small) this.button.hidden = false;
    else if (!this.initializing) this.initializing = this.initInset();
  }

  async initInset() {
    const renderer = new THREE.WebGPURenderer({antialias:true, forceWebGL:!this.webgpu});
    try {
      await renderer.init();
      if (this.disposed) { renderer.dispose(); return; }
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      this.small = renderer;
      this.button.prepend(renderer.domElement);
      this.insets.observe(this.button);
      this.button.hidden = !this.marker.visible;
    } catch (error) {
      renderer.dispose();
      console.warn('Course inset unavailable', error);
    }
  }

  wide(aspect) {
    const camera = this.overview;
    const width = Math.max(this.halfWidth, this.halfHeight * aspect);
    camera.left = -width; camera.right = width;
    camera.top = width/aspect; camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    return camera;
  }

  render(renderer, scene, camera, root) {
    const active = !this.button.hidden && this.aspect;
    this.marker.position.set(root[0], root[1], Math.max(.008, root[2] - .08));
    renderer.render(scene, active && this.wideMain ? this.wide(camera.aspect) : camera);
    if (!active) return;
    if (this.wideMain) {
      this.close.copy(camera, false);
      this.close.aspect = this.aspect;
      this.close.updateProjectionMatrix();
      this.small.render(scene, this.close);
    } else {
      this.small.render(scene, this.wide(this.aspect));
    }
  }

  dispose() {
    this.disposed = true;
    this.insets.disconnect();
    this.small?.dispose();
    this.marker.geometry.dispose();
    this.marker.material.dispose();
  }
}
