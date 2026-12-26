/** What the page is of, as the server wrote it: it never changes. */
import { readConfig } from '../../core/dom.js';
import type { AppConfig } from '../../core/types.js';

export const config = readConfig<AppConfig>();
/** `media`: images, or 3D scenes. `projectName`: the project's folder, which the API routes on. `tasks`: in order, one at least. */
export const { media, projectName, tasks } = config;

/** An image's name, from its URL or its edit key. */
export const filenameOf = (key: string | null): string =>
    decodeURIComponent((key ?? '').split('#')[0].split('/').pop() ?? '');
