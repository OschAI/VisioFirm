/**
 * Parts of a page that load when they are first needed (the 3D view, a tour, the charts).
 *
 * Their files are named after what is in them, so an upgrade of the server
 * takes away those a page opened before it would still ask for. That page
 * keeps working with what it has; `notifyError` offers to load it again when
 * it is given a `PartMissing`.
 */

/** A part that did not load: the server has another version now, or did not answer. */
export class PartMissing extends Error {
    constructor(readonly upgraded: boolean, cause: unknown) {
        super(upgraded ? 'VisioFirm was updated since this page was opened.' : 'The server could not be reached.', { cause });
        this.name = 'PartMissing';
    }
}

/** Whether the server is there, which then no longer has the file. */
async function serverAnswers(): Promise<boolean> {
    try {
        return (await fetch('/api/v1/health', { cache: 'no-store' })).ok;
    } catch {
        return false;
    }
}

export async function loadPart<Part>(load: () => Promise<Part>): Promise<Part> {
    try {
        return await load();
    } catch (error) {
        throw new PartMissing(await serverAnswers(), error);
    }
}
