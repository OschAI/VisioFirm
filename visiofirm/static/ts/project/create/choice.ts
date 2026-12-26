/** What the new project is to be: a project type, or a template of the gallery. The page follows it. */
import type { SetupType, TemplateInfo } from '../../core/types.js';
import type { ImportMedia } from '../importZone.js';

interface Choice {
    /** The type; under a template, the one to go back to with Custom. */
    readonly type: SetupType;
    readonly template: TemplateInfo | null;
}

let choice: Choice = { type: 'Bounding Box', template: null };
export const chosen = (): Choice => choice;

const listeners: Array<(choice: Choice) => void> = [];
/** Told of each choice, in the order asked for. */
export const onChoice = (listener: (choice: Choice) => void): void => { listeners.push(listener); };

function choose(next: Choice): void {
    choice = next;
    for (const listener of listeners) listener(choice);
}
/** Without a type, the one of before the template. */
export const chooseType = (type: SetupType = choice.type): void => choose({ type, template: null });
export const chooseTemplate = (template: TemplateInfo): void => choose({ ...choice, template });

/** What such a project imports. */
export function mediaOf({ type, template }: Choice): ImportMedia {
    if (template) return template.media === 'video' ? 'videos' : template.media === 'scene' ? 'scenes' : 'images';
    if (type.includes('Video')) return 'videos';
    return type === '3D Scene' ? 'scenes' : 'images';
}
