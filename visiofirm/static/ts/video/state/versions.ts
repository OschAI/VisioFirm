/**
 * What the server had on each frame when this page last read or saved it: the
 * tag a save of the frame is checked against, and the objects, to tell a
 * change of someone else's from the page's own.
 */
import { asCopies } from '../../core/annotypes/identity.js';
import { contentOf } from '../../core/api.js';
import type { Annotation } from '../../core/types.js';
import { recognise } from '../../editor/shared/matching.js';
import { changed, type Change } from './change.js';

/** The objects of a frame, made only when they are to be compared: hardly any frame ever is. */
export type Contents = () => readonly Annotation[];

/** What the server may have of a frame by this page's doing. */
interface Possible {
    /** What was read, or sent and not answered. */
    from: Contents;
    /** The tag says who wrote what was read: the same content under another one is somebody else's, unless it was changed here. */
    sent: boolean;
    /** What this page had the server do to it since, in order; it may not have, when its answer was lost. */
    changes: readonly Change[];
}

export interface Version {
    etag: string;
    possible: Possible[];
    /** This page had the server change it since, which gave it another tag. */
    outdated: boolean;
}

/** What someone else put on a frame that was edited here. */
export interface Theirs {
    etag: string;
    contents: Contents;
}

/** The same, and who that was, where it can be told. */
export interface Question extends Theirs {
    by: string;
}

const versions = new Map<number, Map<number, Version>>();
const questions = new Map<number, Map<number, Question>>();
/** The tag of a frame with nothing on it, which the server does not list. */
let emptyTag = '';

const NOTHING: Contents = () => [];
const nothing = (): Theirs => ({ etag: emptyTag, contents: NOTHING });

export function setEmptyTag(tag: string): void {
    emptyTag = tag;
}

const asRead = ({ etag, contents }: Theirs): Version =>
    ({ etag, possible: [{ from: contents, sent: false, changes: [] }], outdated: false });

function versionOf(videoId: number, frame: number): Version {
    const frames = versions.get(videoId) ?? new Map<number, Version>();
    const version = frames.get(frame) ?? asRead(nothing());
    versions.set(videoId, frames.set(frame, version));
    return version;
}

export const tagOf = (videoId: number, frame: number): string => versionOf(videoId, frame).etag;
/** The objects of a frame as this page last read or saved them, with what it had the server do to them since. */
export function baseOf(videoId: number, frame: number): readonly Annotation[] {
    const [{ from, changes }] = versionOf(videoId, frame).possible;
    return changes.reduce(changed, from());
}
/** The frames whose tag is to be read again before they are saved. */
export const outdatedFrames = (videoId: number): number[] =>
    [...versions.get(videoId) ?? []].filter(([, { outdated }]) => outdated).map(([frame]) => frame);

/** The page holds what the server has of a frame; without `read`, that is nothing. */
export function setVersion(videoId: number, frame: number, read?: Theirs): void {
    const frames = versions.get(videoId) ?? new Map<number, Version>();
    versions.set(videoId, frames);
    if (read) frames.set(frame, asRead(read));
    else frames.delete(frame);
}

/** The page shows what was read of a frame: those objects. What it knew of it goes on as the same shapes where something is still `asked`. */
export function showVersion(videoId: number, frame: number, read: Theirs | undefined, asked: boolean): Annotation[] {
    const objects = [...read?.contents() ?? []];
    if (asked) recognise(baseOf(videoId, frame), objects);
    // The page edits the list it shows.
    const shown = [...objects];
    setVersion(videoId, frame, read && { etag: read.etag, contents: () => asCopies(shown, [...read.contents()]) });
    return objects;
}

/** All that is known of a frame, to go back to with `holdVersion`. */
export function heldVersion(videoId: number, frame: number): Version {
    const version = versionOf(videoId, frame);
    return { ...version, possible: [...version.possible] };
}
export function holdVersion(videoId: number, frame: number, version: Version): void {
    versions.set(videoId, (versions.get(videoId) ?? new Map<number, Version>()).set(frame, version));
}

/** A save was sent and not answered: the server may have it. */
export function maybeStored(videoId: number, frame: number, from: Contents): void {
    versionOf(videoId, frame).possible.push({ from, sent: true, changes: [] });
}

/** The server changed the objects of these frames, or of all, as this page asked; not `surely` when its answer was lost. */
export function changedHere(videoId: number, change: Change, frames: ReadonlySet<number> | null, surely: boolean): void {
    for (const [frame, version] of versions.get(videoId) ?? []) {
        if (frames && !frames.has(frame)) continue;
        const now = version.possible.map((one) => ({ ...one, changes: [...one.changes, change] }));
        version.possible = surely ? now : [...version.possible, ...now];
        version.outdated = true;
    }
}

/** The same, and the server told the tags that these frames have since. */
export function storedHere(videoId: number, change: Change, etags: Readonly<Record<string, string>>): void {
    for (const [number, etag] of Object.entries(etags)) {
        const now = changed(baseOf(videoId, Number(number)), change);
        setVersion(videoId, Number(number), { etag, contents: () => now });
    }
}

/** Whether `content` is this one, and by this page's doing. */
function isOwn({ from, sent, changes }: Possible, content: string): boolean {
    let objects = from();
    let own = sent;
    for (const change of changes) {
        own ||= objects.some(change.of);
        objects = changed(objects, change);
    }
    return own && contentOf(objects) === content;
}

/**
 * Take the tag the server has now, when what it has is this page's own: what
 * was changed there meanwhile, for the page to do as well. Null when it is not.
 */
export function renewVersion(videoId: number, frame: number, now: Theirs = nothing()): readonly Change[] | null {
    const version = versionOf(videoId, frame);
    version.outdated = false;
    if (version.etag === now.etag) return [];
    const content = contentOf(now.contents());
    const own = version.possible.find((one) => isOwn(one, content));
    if (!own) return null;
    const known = own.changes.reduce(changed, own.from());
    setVersion(videoId, frame, { etag: now.etag, contents: () => {
        const again = now.contents();
        recognise(known, again);
        return again;
    } });
    return own.changes;
}

/** What wrote these, by the origin of proposals beside all that was there; a person otherwise. */
function writerOf(before: readonly Annotation[], now: readonly Annotation[]): string {
    const lines = (objects: readonly Annotation[]): string[] => objects.map((object) => contentOf([object]));
    const [old, there] = [new Set(lines(before)), new Set(lines(now))];
    const added = now.filter((object) => !old.has(contentOf([object])));
    const allFrom = (origin: string): boolean => added.length > 0 && added.every((object) => object.origin?.startsWith(origin));
    if (![...old].every((line) => there.has(line))) return 'someone';
    return allFrom('tracker:') ? 'tracking' : allFrom('agent:') ? 'the assistant' : 'someone';
}

/** Someone else changed a frame edited here: which of the two stays is asked. */
export function ask(videoId: number, frame: number, now: Theirs = nothing()): void {
    const by = writerOf(versionOf(videoId, frame).possible[0]?.from() ?? [], now.contents());
    questions.set(videoId, (questions.get(videoId) ?? new Map<number, Question>()).set(frame, { ...now, by }));
}

export function dropQuestion(videoId: number, frame: number): void {
    questions.get(videoId)?.delete(frame);
}

/** The frames that is asked about, by their number, in order. */
export const askedAbout = (videoId: number): Array<[number, Question]> =>
    [...questions.get(videoId) ?? []].sort(([a], [b]) => a - b);
