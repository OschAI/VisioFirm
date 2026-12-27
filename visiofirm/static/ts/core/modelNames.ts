/** What people call a model, from the name of its weights. */

/** What a weight's suffix means, where the suffix alone would mislead. */
const VARIANTS: Record<string, string> = {
    'text': 'text regions',            // finds writing, as oriented boxes -- not text prompts
    'seg-pf': 'prompt-free',           // YOLOE's built-in vocabulary
    'objv1-150': '',
    'sem': '',
    'sem-ade20k': '',
    'objv1-seg': 'seg',
    'oiv7': '',
    'spp': 'SPP',
    'tiny': 'tiny',
};

const SIZES: Record<string, string> = { n: 'nano', s: 'small', m: 'medium', l: 'large', x: 'extra large',
                                         t: 'tiny', b: 'base', c: 'compact', e: 'extended' };

/** "yolo26n-seg.pt" -> "YOLO26 nano · seg"; "yoloe-26s-seg-pf.pt" -> "YOLOE-26 small · prompt-free" */
export function modelName(weight: string): string {
    if (weight === 'tiny' || weight === 'grounding_dino_tiny') return 'Grounding DINO Tiny';
    if (weight === 'base' || weight === 'grounding_dino_base') return 'Grounding DINO Base';
    if (weight === 'eomt-small-coco') return 'EoMT small';
    if (weight === 'eomt-large-ade') return 'EoMT large';
    if (weight === 'upernet-convnext-tiny') return 'UperNet ConvNeXt-T';
    if (weight === 'segformer-b0-ade') return 'SegFormer-B0';
    const detr = weight.match(/^rtdetr-v2-r(\d+)$/);
    if (detr) return `RT-DETRv2 R${detr[1]}`;
    // "u" marks ultralytics' anchor-free retrains of YOLOv3/v5, and "6" the
    // P6 (1280 px) variants; neither is a size.
    const stem = weight.replace(/\.pt$/, '').replace(/u(?=$|-)/, '');
    const match = stem.match(/^yolo(e-)?(v)?(\d+)([nsmlxtbce])?(6)?(?:-(.+))?$/);
    if (!match) return stem;
    const [, yoloe, v, version, size, p6, variant] = match;
    const family = yoloe ? `YOLOE-${version}` : `YOLO${v && Number(version) < 11 ? 'v' : ''}${version}`;
    const shown = variant === undefined ? '' : (VARIANTS[variant] ?? variant);
    return [`${family}${size ? ` ${SIZES[size] ?? size}` : ''}${p6 ? ' P6' : ''}`, shown]
        .filter(Boolean).join(' · ');
}
