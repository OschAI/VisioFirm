/**
 * Settings > Annotation display: every preference, saved as it changes, with
 * a preview drawn by the editor's own style code.
 */

import { drawLabelTag, getResolvedAnnotationStyle, setCurrentStyleConfig } from './annotationStyles.js';
import { h, requireId } from './dom.js';
import { onPreferencesChange, PREFERENCE_GROUPS, preferenceRows, preferences, resetPreferences } from './preferences.js';
import type { Annotation } from './types.js';

const status = requireId('preferences-status');
const preview = h('canvas', { class: 'vf-pref-preview__canvas', width: '320', height: '160', 'aria-label': 'Preview' });

type Sample = Annotation & { x: number; y: number; width: number; height: number };

const SAMPLES: Sample[] = [
    { type: 'rect', label: 'car', x: 30, y: 44, width: 120, height: 84, rotation: 0, isPreannotation: false },
    { type: 'rect', label: 'person', x: 186, y: 30, width: 100, height: 110, rotation: 0, isPreannotation: true, confidence: 0.87 },
];
setCurrentStyleConfig(null, ['car', 'person']);

function drawPreview(): void {
    const ctx = preview.getContext('2d');
    if (!ctx) return;
    const background = ctx.createLinearGradient(0, 0, preview.width, preview.height);
    background.addColorStop(0, '#94a3b8');
    background.addColorStop(1, '#475569');
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, preview.width, preview.height);
    for (const sample of SAMPLES) {
        const style = getResolvedAnnotationStyle(sample);
        ctx.save();
        ctx.globalAlpha = style.alpha;
        ctx.fillStyle = style.fillColor;
        ctx.fillRect(sample.x, sample.y, sample.width, sample.height);
        ctx.setLineDash(style.dash);
        ctx.lineWidth = style.strokeWidth;
        ctx.strokeStyle = style.strokeColor;
        ctx.strokeRect(sample.x, sample.y, sample.width, sample.height);
        ctx.restore();
        if (preferences.show_labels) drawLabelTag(ctx, sample, sample.x, sample.y);
    }
}

function render(): void {
    const form = requireId('preferences-form');
    form.replaceChildren(
        h('section', { class: 'vf-card vf-pref-preview' },
            preview,
            h('p', { class: 'vf-muted' },
              'An annotation (car) and a prediction (person) as the editor will draw them, with the project\'s default layout.')),
        ...PREFERENCE_GROUPS.map(group => h('section', { class: 'vf-card vf-pref-group' },
            h('h2', {}, h('i', { class: `fa-solid ${group.icon}`, 'aria-hidden': 'true' }), group.title),
            ...preferenceRows(group.fields, status))),
    );
    drawPreview();
}

onPreferencesChange(drawPreview);
requireId('preferences-reset').addEventListener('click', () => {
    void resetPreferences().then(() => {
        render();
        status.textContent = 'Defaults restored';
    });
});
render();
