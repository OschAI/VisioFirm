/** What the GPU holds for things drawn with three.js, which lets go of it only when told to. */
import { LineSegments, Mesh, Points, Sprite, SpriteMaterial, type Material, type Object3D } from 'three';

function releaseMaterial(material: Material): void {
    if (material instanceof SpriteMaterial) material.map?.dispose();
    material.dispose();
}

/** Let go of the GPU's buffers, textures and shaders of `root` and all in it, but for a material that is `kept` for more to be drawn with. */
export function release(root: Object3D, kept: Material | null = null): void {
    root.traverse((part) => {
        if (!(part instanceof Mesh || part instanceof LineSegments || part instanceof Points || part instanceof Sprite)) return;
        part.geometry.dispose();
        const materials: Material[] = [part.material].flat();
        for (const material of materials) if (material !== kept) releaseMaterial(material);
    });
}
