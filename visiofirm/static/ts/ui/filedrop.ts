/**
 * Files dropped or picked, from any drop zone: the import dialogs, the
 * assistant, a model upload.
 *
 * The file inputs stay hidden. A click anywhere on the zone opens the file
 * picker; buttons inside it are the keyboard's way in, since a zone that was
 * itself a button could not hold them. A dropped folder is walked to its files.
 *
 *     <div class="drop-zone">Drop a model file or <button type="button">choose one</button></div>
 *     <input type="file" hidden accept=".pt,.onnx">
 *     bindFileDrop(zone, { files: input, onFiles: (files) => upload(files) });
 */

export interface FileDropOptions {
    /** The hidden input a click or Enter opens. */
    files: HTMLInputElement;
    /** A second hidden input with `webkitdirectory`, and the control that opens it. */
    folder?: { input: HTMLInputElement; opener: HTMLElement };
    onFiles: (files: File[]) => void;
}

function readEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
    return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

/** Every file under a dropped entry; `readEntries` answers in pages until it answers empty. */
async function filesUnder(entry: FileSystemEntry): Promise<File[]> {
    if (entry.isFile) {
        const fileEntry = entry as FileSystemFileEntry;
        return [await new Promise<File>((resolve, reject) => fileEntry.file(resolve, reject))];
    }
    if (!entry.isDirectory) return [];
    const reader = (entry as FileSystemDirectoryEntry).createReader();
    const files: File[] = [];
    for (let page = await readEntries(reader); page.length; page = await readEntries(reader)) {
        for (const child of page) files.push(...await filesUnder(child));
    }
    return files;
}

/** The files of a drop, folders walked. */
export async function droppedFiles(transfer: DataTransfer): Promise<File[]> {
    const entries = Array.from(transfer.items)
        .map((item) => item.webkitGetAsEntry())
        .filter((entry): entry is FileSystemEntry => entry !== null);
    if (!entries.length) return Array.from(transfer.files);
    return (await Promise.all(entries.map(filesUnder))).flat();
}

/** Make `zone` take dropped files, and open the picker on a click, Enter or Space. */
export function bindFileDrop(zone: HTMLElement, { files, folder, onFiles }: FileDropOptions): void {
    // A click anywhere, a "choose files" button inside included, opens the picker.
    zone.addEventListener('click', () => files.click());
    folder?.opener.addEventListener('click', (event) => {
        event.stopPropagation();
        folder.input.click();
    });
    for (const input of [files, folder?.input]) {
        input?.addEventListener('change', () => {
            onFiles(Array.from(input.files ?? []));
            input.value = '';
        });
    }
    zone.addEventListener('dragover', (event) => {
        event.preventDefault();
        zone.classList.add('dragover');
    });
    zone.addEventListener('dragleave', (event) => {
        if (!zone.contains(event.relatedTarget as Node | null)) zone.classList.remove('dragover');
    });
    zone.addEventListener('drop', async (event) => {
        event.preventDefault();
        zone.classList.remove('dragover');
        if (event.dataTransfer) onFiles(await droppedFiles(event.dataTransfer));
    });
}
