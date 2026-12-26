import type { SetupType } from '../core/types.js';

/**
 * What each project type is, for the new-project page: one entry per setup
 * type, grouped by domain. Features and export formats are only those the
 * editor and the exporters really have.
 */

export interface TaskInfo {
    name: string;
    blurb: string;
    /** The card animation, under /static/img; none for text-only types. */
    clip?: string;
    features: readonly string[];
    exports: readonly string[];
    fresh?: boolean;
}

export interface TaskGroup {
    name: string;
    types: readonly SetupType[];
}

export interface TaskDomain {
    name: string;
    /** A Font Awesome icon name. */
    icon: string;
    groups: readonly TaskGroup[];
}

export const TASKS: Record<SetupType, TaskInfo> = {
    'Bounding Box': {
        name: 'Object detection',
        blurb: 'An axis-aligned box around each object.',
        clip: 'bb_logo',
        features: [
            'Rectangle tool with resize handles',
            'Pre-annotation with Grounding DINO, YOLO or RT-DETRv2',
            'The assistant and MCP agents can annotate for you',
        ],
        exports: ['COCO', 'YOLO', 'Pascal VOC', 'CSV'],
    },
    'Oriented Bounding Box': {
        name: 'Oriented detection',
        blurb: 'Rotated boxes, for aerial and document images.',
        clip: 'obb_logo',
        features: [
            'Rectangles with a rotation handle',
            'Pre-annotation with DOTA-trained YOLO OBB models',
        ],
        exports: ['YOLO-OBB', 'CSV'],
    },
    Segmentation: {
        name: 'Instance segmentation',
        blurb: 'A polygon outline for every object.',
        clip: 'seg_logo',
        features: [
            'Polygon tool with point editing',
            'One-click masks with SAM 2.1 or EfficientSAM3',
            'Pre-annotation with segmentation models',
        ],
        exports: ['COCO', 'YOLO-seg', 'Masks'],
    },
    'Semantic Segmentation': {
        name: 'Semantic segmentation',
        blurb: 'A class for every pixel.',
        clip: 'semseg_logo',
        features: [
            'Brush, eraser, fill and polygon fill',
            'One-click fills with SAM 2.1 or EfficientSAM3',
            'Pre-annotation with EoMT, UperNet, SegFormer or YOLO26-sem',
        ],
        exports: ['Class PNGs', 'COCO (RLE)'],
        fresh: true,
    },
    Classification: {
        name: 'Classification',
        blurb: 'One class per image.',
        clip: 'classif_logo',
        features: [
            'A click or a number key gives the image its class',
            'CLIP zero-shot pre-annotation',
        ],
        exports: ['CSV'],
    },
    '3D Bounding Box': {
        name: '3D boxes from photos',
        blurb: 'Metric cuboids lifted from the depth estimated in a photograph.',
        clip: 'box3d_logo',
        features: [
            'Depth from a single photo with MoGe-2',
            'One-click 3D boxes from a SAM mask',
            'Cuboids with yaw, pitch and roll; top, side and front views',
        ],
        exports: ['KITTI', 'nuScenes', 'CSV'],
    },
    '3D Scene': {
        name: 'Point clouds & meshes',
        blurb: 'Cuboids in scans and models: PLY, PCD, LAS, OBJ, glTF, STL.',
        clip: 'scene3d_logo',
        features: [
            'PLY, PCD, LAS/LAZ, OBJ, glTF/GLB and STL',
            'One-click boxes around objects',
            'Top, side and front views; fit a box to its points',
            'The file\'s coordinates are kept; only the view is levelled',
        ],
        exports: ['KITTI', 'nuScenes'],
        fresh: true,
    },
    'Multi-task': {
        name: 'Several tasks',
        blurb: 'Boxes, rotated boxes, polygons, keypoints, polylines, points and image classes on the same images.',
        clip: 'bb_logo',
        features: [
            'A task per kind of annotation, each with its own classes and attributes',
            'Switch task with Alt+1\u20139; the others stay visible, faded',
            'Each task exports on its own, or all of them in one VisioFirm file',
        ],
        exports: ['COCO', 'YOLO', 'CSV', 'VisioFirm JSONL'],
        fresh: true,
    },
    'Video Detection': {
        name: 'Video detection',
        blurb: 'Boxes across frames, with tracking.',
        clip: 'video_det_logo',
        features: [
            'Boxes on keyframes, filled in between',
            'Interpolation, OpenCV trackers or SAM 2.1',
            'Choose how many frames per second to annotate',
        ],
        exports: ['COCO video', 'MOT'],
    },
    'Video Segmentation': {
        name: 'Video segmentation',
        blurb: 'Polygons across frames.',
        clip: 'video_seg_logo',
        features: [
            'Polygons on keyframes, propagated with SAM 2.1',
            'Choose how many frames per second to annotate',
        ],
        exports: ['COCO video', 'Mask sequences', 'Mask videos'],
    },
    'Text Recognition (OCR)': {
        name: 'Text recognition (OCR)',
        blurb: 'Text regions transcribed in reading order, with optional entity classes.',
        features: [
            'Draw a text box and the local model fills its transcription at once',
            'Reading order tool, Alt+↑/↓ reorder, and an inline list with confidence filters',
            'RapidOCR (PP-OCRv5 ONNX) by default; docTR and Tesseract when installed',
            'Full-text search, COCO-Text, ICDAR, PAGE-XML and PaddleOCR exports',
        ],
        exports: ['COCO-Text', 'ICDAR', 'PAGE-XML', 'PaddleOCR', 'TXT', 'CSV'],
        fresh: true,
    },
    'Video Keypoints': {
        name: 'Video keypoints',
        blurb: 'Poses across frames: each joint tracked on its own.',
        clip: 'video_det_logo',
        features: [
            'Skeleton keyframes with per-joint visibility',
            'Interpolation or Lucas-Kanade optical flow per point',
            'Persistent tracks with per-track and per-frame attributes',
        ],
        exports: ['COCO video'],
        fresh: true,
    },
};

export const DOMAINS: readonly TaskDomain[] = [
    {
        name: 'Computer vision',
        icon: 'eye',
        groups: [
            {
                name: 'Visual perception',
                types: ['Bounding Box', 'Oriented Bounding Box', 'Segmentation', 'Semantic Segmentation',
                        'Classification', 'Multi-task'],
            },
            { name: '3D perception', types: ['3D Bounding Box', '3D Scene'] },
        ],
    },
    {
        name: 'Video streams',
        icon: 'video',
        groups: [{ name: 'Tracking', types: ['Video Detection', 'Video Segmentation', 'Video Keypoints'] }],
    },
    { name: 'Text', icon: 'font', groups: [{ name: 'Recognition', types: ['Text Recognition (OCR)'] }] },
    { name: 'Audio', icon: 'wave-square', groups: [] },
];
