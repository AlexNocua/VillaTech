import * as THREE from "https://cdn.jsdelivr.net/npm/three@0.187.0/build/three.module.js";

const canvas = document.querySelector("[data-location-3d]");
const panel = canvas?.closest(".location__map-panel");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

if (canvas && panel && !reducedMotion && window.WebGLRenderingContext) {
  try {
    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
    camera.position.set(0, 1.5, 18);
    const group = new THREE.Group();
    group.rotation.set(-0.76, -0.14, 0.16);
    group.scale.setScalar(.46);
    scene.add(group);

    const points = [[-1,6],[1,5.4],[2.3,4.1],[3.8,3.6],[4.2,2.4],[6.1,1.1],[5.6,-.6],[3.7,-1.7],[2.8,-3.7],[3.5,-5.5],[2.2,-7.1],[2.5,-9.1],[.9,-10.1],[.2,-12.6],[-1.6,-12.4],[-2.8,-10.1],[-4.7,-9.5],[-5.4,-7.2],[-7.2,-5.7],[-7.5,-3.2],[-8.7,-1.2],[-7.7,.8],[-8.5,3.1],[-6.8,4.7],[-5.7,6.5],[-3.4,7.4],[-1.8,6.2]];
    const shape = new THREE.Shape();
    points.forEach(([x, y], index) => index ? shape.lineTo(x, y) : shape.moveTo(x, y));
    shape.closePath();
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: 1.05, bevelEnabled: true, bevelSegments: 2, bevelSize: .18, bevelThickness: .18 });
    geometry.center();
    group.add(new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0x159447, emissive: 0x062516, emissiveIntensity: .55, metalness: .35, roughness: .48, transparent: true, opacity: .92 })));
    group.add(new THREE.LineSegments(new THREE.EdgesGeometry(geometry, 20), new THREE.LineBasicMaterial({ color: 0xbaff43, transparent: true, opacity: .82 })));

    const beacon = new THREE.Group();
    const cone = new THREE.Mesh(new THREE.ConeGeometry(.34, 1.25, 16), new THREE.MeshBasicMaterial({ color: 0xeaff9e })); cone.position.z = 1.2;
    const ring = new THREE.Mesh(new THREE.RingGeometry(.48, .55, 36), new THREE.MeshBasicMaterial({ color: 0x8fd400, transparent: true, opacity: .85, side: THREE.DoubleSide })); ring.position.z = 1.08;
    beacon.add(cone, ring, new THREE.PointLight(0x8fd400, 15, 11)); beacon.position.set(.18, .4, .55); group.add(beacon);
    scene.add(new THREE.HemisphereLight(0xc9ffb0, 0x03111d, 2.4)); const key = new THREE.DirectionalLight(0xffffff, 2.8); key.position.set(4, 7, 8); scene.add(key);

    let active = true, pointerX = -.14, pointerY = 0, frame = 0;
    const resize = () => { const { width, height } = panel.getBoundingClientRect(); renderer.setSize(width, height, false); camera.aspect = width / height; camera.updateProjectionMatrix(); };
    const render = (time) => { if (!active) return; const wave = Math.sin(time * .0012); group.rotation.y += ((pointerX + wave * .16) - group.rotation.y) * .032; group.rotation.x += ((-.76 + pointerY * .14 + Math.cos(time * .001) * .035) - group.rotation.x) * .04; beacon.position.z = .55 + wave * .18; beacon.rotation.z = time * .0008; ring.scale.setScalar(1 + (wave + 1) * .08); renderer.render(scene, camera); frame = requestAnimationFrame(render); };
    panel.addEventListener("pointermove", (event) => { const bounds = panel.getBoundingClientRect(); pointerX = (event.clientX - bounds.left) / bounds.width * .38 - .19; pointerY = (event.clientY - bounds.top) / bounds.height * .4 - .2; });
    panel.addEventListener("pointerleave", () => { pointerX = -.14; pointerY = 0; });
    const observer = new IntersectionObserver(([entry]) => { active = entry.isIntersecting; if (active && !frame) frame = requestAnimationFrame(render); if (!active && frame) { cancelAnimationFrame(frame); frame = 0; } }, { threshold: .08 });
    new ResizeObserver(resize).observe(panel); observer.observe(panel); resize();
    canvas.style.opacity = "1";
    panel.querySelector(".colombia-map").style.visibility = "hidden";
    frame = requestAnimationFrame(render);
  } catch { canvas.remove(); }
}
