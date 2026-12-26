/** The project type or template chosen, shown large: what it is, what it has, what it exports. */
import { h, plural, requireId, requireQuery } from '../../core/dom.js';
import type { SetupType, TemplateInfo } from '../../core/types.js';
import { DOMAINS, TASKS } from '../catalog.js';
import { onChoice } from './choice.js';

const STILL = matchMedia('(prefers-reduced-motion: reduce)').matches;

/**
 * A card animation. A video made by script autoplays only once its `muted`
 * property is set (the attribute is not enough), and not at all for those
 * who asked for less motion: they see its first frame.
 */
function play(video: HTMLVideoElement, clip: string): void {
    video.src = `/static/img/${clip}.mp4`;
    video.muted = true;
    if (!STILL) video.play().catch((): void => undefined);
}

export function clipElement(clip: string): HTMLVideoElement {
    const video = h('video', { loop: true, playsinline: true, preload: 'metadata', 'aria-hidden': 'true' });
    play(video, clip);
    return video;
}

const root = requireId('task-hero');
const media = requireQuery('.np-hero__media', root);
const video = h('video', { loop: true, playsinline: true, preload: 'auto', 'aria-hidden': 'true' });
media.append(video);

/** Where a type sits: "Computer vision · 3D perception". */
function kicker(type: SetupType): string {
    for (const domain of DOMAINS) {
        const group = domain.groups.find((g) => g.types.includes(type));
        if (group) return `${domain.name} · ${group.name}`;
    }
    return '';
}

interface Preview {
    kicker: string;
    title: string;
    blurb: string;
    features: readonly string[];
    exports: readonly string[];
    clip?: string;
}

const previewOf = (type: SetupType): Preview => ({ ...TASKS[type], kicker: kicker(type), title: TASKS[type].name });

function templatePreview({ name, description, media: kind, document: { tasks, fields, columns } }: TemplateInfo): Preview {
    const listed = (items: readonly unknown[], noun: string, names: string[]): string[] =>
        (items.length ? [`${plural(items.length, noun)}: ${names.join(', ')}`] : []);
    return {
        kicker: `Template · ${kind}`, title: name, blurb: description,
        features: [
            `${plural(tasks.length, 'task')}: ${tasks.map((task) => task.name ?? task.key).join(', ')}`,
            ...listed(fields, 'item field', fields.map((field) => field.key)),
            ...listed(columns, 'custom column', columns.map((column) => column.name)),
            'Ready-made tasks, fields and columns you can change later in settings',
        ],
        exports: tasks.map((task) => task.type),
    };
}

onChoice(({ type, template }) => {
    const shown = template ? templatePreview(template) : previewOf(type);
    media.classList.toggle('is-template', template !== null);
    media.classList.toggle('is-text', !template && !shown.clip);
    video.hidden = !shown.clip;
    video.style.display = shown.clip ? '' : 'none';
    if (shown.clip) play(video, shown.clip);
    else {
        video.pause();
        video.removeAttribute('src');
    }
    requireQuery('[data-kicker]', root).textContent = shown.kicker;
    requireQuery('[data-title]', root).textContent = shown.title;
    requireQuery('[data-blurb]', root).textContent = shown.blurb;
    requireQuery('[data-features]', root).replaceChildren(...shown.features.map((feature) => h('li', {}, feature)));
    requireQuery('[data-exports]', root).replaceChildren(...shown.exports.map((format) => h('span', {}, format)));
});
