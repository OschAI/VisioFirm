/** Files the server sent, and the browser's downloads. */
import type { ExportContents } from './types.js';

/** A file the server sent, held in the page until it is saved. */
export interface ReceivedFile {
    blob: Blob;
    name: string;
    missing: MissingFiles | null;
    /** Of an export of images. */
    contents: ExportContents | null;
}

/** Files that an archive lacks, as they are gone: how many, and the names of the first. */
export interface MissingFiles {
    count: number;
    names: string[];
}

/** Read a streamed Response into a file, named as the server named it. */
export async function receiveFile(response: Response, fallbackName: string): Promise<ReceivedFile> {
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') ?? '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    const missing = response.headers.get('X-Missing-Files');
    const contents = response.headers.get('X-Export-Contents');
    return {
        blob, name: match ? match[1] : fallbackName,
        missing: missing ? JSON.parse(missing) as MissingFiles : null,
        contents: contents ? JSON.parse(contents) as ExportContents : null,
    };
}

/** Hand a file to the browser's downloads. */
export function saveFile({ blob, name }: ReceivedFile): void {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    // Revoked once the browser has started on it.
    window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
