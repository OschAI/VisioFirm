/** The console's requests. Each belongs to a section: once another is opened, its answer goes nowhere. */
import { request } from '../core/api.js';
import { latest } from '../core/latest.js';

export type Section = (main: HTMLElement) => Promise<void>;

let open: (section: string) => Promise<void> = () => Promise.resolve();
/** Draw a section, again when it is the one in view. */
export const show = (section: string): Promise<void> => open(section);
export function showWith(opener: typeof open): void {
    open = opener;
}

/** Every drawing of a section: one still loading when another is asked for goes no further. */
export const drawings = latest();
/** The section opened, however often it is drawn again. */
export const sections = latest();
/** What waits for this goes no further. A new one each time: nothing else holds it, so both are forgotten. */
const abandoned = (): Promise<never> => new Promise(() => {});

/** An answer of the console's API, given only while the section that asked for it is the one in view. */
export async function get<T>(path: string, query: Record<string, string | number | null> = {}): Promise<T> {
    const isLatest = drawings.watch();
    try {
        const answer = await request<T>('GET', `/admin${path}`, { query });
        return isLatest() ? answer : await abandoned();
    } catch (error) {
        if (isLatest()) throw error;
        return abandoned();
    }
}
/** The same for a change: what follows it, often showing its section again, is not for one opened since. */
export async function send<T>(method: string, path: string, json: unknown): Promise<T> {
    const isLatest = sections.watch();
    const answer = await request<T>(method, `/admin${path}`, { json });
    return isLatest() ? answer : abandoned();
}
