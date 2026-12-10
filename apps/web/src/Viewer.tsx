import { useEffect, useRef } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

// The GLB is glTF Y-up metres: CAD (x, y, z) mm -> (x, z, -y) / 1000.
// The viewer converts back to the CAD frame (Z-up, mm) with one root transform:
// rotate +90 deg about X, then scale by 1000. Everything in the scene is then in job mm.
export function gltfRootToCad(root: THREE.Object3D) {
  root.rotation.set(Math.PI / 2, 0, 0);
  root.scale.setScalar(1000);
}

type Props = {
  currentUrl: string | null;
  previewUrl: string | null;
  selected: string | null;
  lockedFeatures: string[];
  onSelect: (featureId: string | null, ref: string | null) => void;
};

const COLORS = { base: 0x8fa3b8, hole: 0xe0a030, locked: 0x2e9d5b, selected: 0x2f6fde, preview: 0xd9822b };

async function loadGlb(url: string): Promise<THREE.Group> {
  const gltf = await new GLTFLoader().loadAsync(url);
  const root = new THREE.Group();
  root.add(gltf.scene);
  gltfRootToCad(gltf.scene);
  gltf.scene.updateMatrixWorld(true);
  gltf.scene.traverse((o) => {
    if ((o as THREE.Mesh).isMesh) (o as THREE.Mesh).geometry.computeVertexNormals();
  });
  return root;
}

function featureOf(o: THREE.Object3D | null): { feature_id: string; ref: string } | null {
  while (o) {
    if (o.userData?.feature_id) return o.userData as { feature_id: string; ref: string };
    o = o.parent;
  }
  return null;
}

export default function Viewer({ currentUrl, previewUrl, selected, lockedFeatures, onSelect }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const state = useRef<{ scene: THREE.Scene; camera: THREE.PerspectiveCamera; renderer: THREE.WebGLRenderer; controls: OrbitControls; current?: THREE.Group; preview?: THREE.Group } | null>(null);
  const propsRef = useRef({ selected, lockedFeatures, onSelect });
  propsRef.current = { selected, lockedFeatures, onSelect };

  useEffect(() => {
    const el = host.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    if (!renderer.capabilities.isWebGL2) console.warn("WebGL 2 not available");
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.setSize(el.clientWidth, el.clientHeight);
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf4f5f7);
    THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
    const camera = new THREE.PerspectiveCamera(40, el.clientWidth / el.clientHeight, 1, 20000);
    camera.up.set(0, 0, 1);
    camera.position.set(180, -260, 320);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(180, 70, 0);
    controls.update();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 1.6);
    sun.position.set(200, -300, 600);
    scene.add(sun);
    const grid = new THREE.GridHelper(1000, 40, 0xc5cad3, 0xdde1e6);
    grid.rotation.x = Math.PI / 2;
    grid.position.z = -0.01;
    scene.add(grid);
    scene.add(new THREE.AxesHelper(60)); // red X, green Y, blue Z at the part datum
    state.current = { scene, camera, renderer, controls };

    const ray = new THREE.Raycaster();
    let down = { x: 0, y: 0 };
    const onDown = (e: PointerEvent) => (down = { x: e.clientX, y: e.clientY });
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4) return; // a drag orbits; a click selects
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
      const target = state.current?.current;
      const hit = target ? ray.intersectObject(target, true)[0] : undefined;
      const f = featureOf(hit?.object ?? null);
      propsRef.current.onSelect(f?.feature_id ?? null, f?.ref ?? null);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    const onResize = () => {
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(el.clientWidth, el.clientHeight);
    };
    window.addEventListener("resize", onResize);
    let raf = 0;
    const loop = () => { raf = requestAnimationFrame(loop); renderer.render(scene, camera); };
    loop();
    // Test hook: world-space facts about what is on screen, in job mm.
    (window as any).__shopforge = {
      worldBox: (which: "current" | "preview" = "current") => {
        const g = state.current?.[which];
        if (!g) return null;
        const b = new THREE.Box3().setFromObject(g);
        return [b.min.x, b.min.y, b.min.z, b.max.x, b.max.y, b.max.z];
      },
      featureCenter: (featureId: string, which: "current" | "preview" = "current") => {
        const g = state.current?.[which];
        const b = new THREE.Box3();
        g?.traverse((o) => { if (o.userData?.feature_id === featureId) b.expandByObject(o); });
        if (b.isEmpty()) return null;
        const c = b.getCenter(new THREE.Vector3());
        return [c.x, c.y, c.z];
      },
      pickAt: (x: number, y: number, z: number) => {
        // project a job-frame point to the screen and return the pixel, for click tests
        const v = new THREE.Vector3(x, y, z).project(camera);
        const r = renderer.domElement.getBoundingClientRect();
        return [r.left + ((v.x + 1) / 2) * r.width, r.top + ((1 - v.y) / 2) * r.height];
      },
    };
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, []);

  // load current revision mesh
  useEffect(() => {
    let cancelled = false;
    const s = state.current!;
    if (!currentUrl) return;
    loadGlb(currentUrl).then((g) => {
      if (cancelled) return;
      if (s.current) s.scene.remove(s.current);
      s.current = g;
      s.scene.add(g);
      // frame the part: look from the -Y side, above, at the centre of its bounding box
      const box = new THREE.Box3().setFromObject(g);
      const c = box.getCenter(new THREE.Vector3());
      const r = box.getSize(new THREE.Vector3()).length();
      s.controls.target.copy(c);
      s.camera.position.set(c.x, c.y - 0.9 * r, c.z + 1.0 * r);
      s.controls.update();
      paint();
      document.body.dataset.meshLoaded = String(Date.now());
    });
    return () => { cancelled = true; };
  }, [currentUrl]);

  // load preview mesh (proposed revision) as a translucent overlay
  useEffect(() => {
    let cancelled = false;
    const s = state.current!;
    if (s.preview) { s.scene.remove(s.preview); s.preview = undefined; }
    if (!previewUrl) { paint(); return; }
    loadGlb(previewUrl).then((g) => {
      if (cancelled) return;
      g.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh) m.material = new THREE.MeshStandardMaterial({ color: COLORS.preview, transparent: true, opacity: 0.45, depthWrite: false });
      });
      g.position.z = 0.02;
      s.preview = g;
      s.scene.add(g);
      paint();
      document.body.dataset.previewLoaded = String(Date.now());
    });
    return () => { cancelled = true; };
  }, [previewUrl]);

  useEffect(() => paint(), [selected, lockedFeatures.join(",")]);

  function paint() {
    const s = state.current;
    if (!s?.current) return;
    const ghost = !!s.preview;
    s.current.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      const f = featureOf(m)!;
      const isHole = f.feature_id.startsWith("hole");
      let color = isHole ? (propsRef.current.lockedFeatures.includes(f.feature_id) ? COLORS.locked : COLORS.hole) : COLORS.base;
      if (f.feature_id === propsRef.current.selected) color = COLORS.selected;
      m.material = new THREE.MeshStandardMaterial({ color, metalness: 0.2, roughness: 0.6, transparent: ghost, opacity: ghost ? 0.35 : 1, side: THREE.DoubleSide });
    });
  }

  return <div ref={host} className="viewer" data-testid="viewer" />;
}
