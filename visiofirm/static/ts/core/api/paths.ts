/** Names in addresses. No other file escapes one: tools/check_addresses.mjs. */

/** The parts that a browser folds away when it reads an address: "/classes/.." is "/", and what is asked of a class hits the project. */
const FOLDED = /^(\.|%2e){0,2}$/i;

/** Whether a name can be a part of an address. */
const canBeSegment = (name: string): boolean => !FOLDED.test(encodeURIComponent(name));

/** A name as one part of an address. One that would lead elsewhere is an error, before anything is asked. */
export function segment(name: string): string {
    if (!canBeSegment(name)) throw new Error(name ? `“${name}” cannot be part of an address: nothing was sent.` : 'A name is missing: nothing was sent.');
    return encodeURIComponent(name);
}

/** The start of a project's and an organisation's paths. */
export const project = (name: string): string => `/projects/${segment(name)}`;
export const org = (slug: string): string => `/orgs/${segment(slug)}`;
/** The page of a project's images, or the video editor. */
export const editorOf = (name: string): string => `/annotation/${segment(name)}`;
