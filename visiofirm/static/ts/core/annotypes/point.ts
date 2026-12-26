/** Points: one click marks one location. */
import type { AnnotationTypeUI } from './registry.js';

export const POINT_UI: AnnotationTypeUI = {
    key: 'point',
    icon: 'fa-solid fa-location-dot',
    shape: 'point',
    perItem: false,
    tools: ['point', 'select'],
    rotates: false,
    paints: false,
    models: 'detect',
    fromOutline: () => null,
};
