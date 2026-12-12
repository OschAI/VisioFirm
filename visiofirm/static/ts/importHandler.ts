import { uploadFiles } from './chunkedUpload.js';
import { api } from './api.js';
import type { UploadProgress } from './types.js';

/** The upload the dialog last completed, to create or extend a project with. */
let storedUploadId: string | null = null;

function isFileEntry(entry: FileSystemEntry): entry is FileSystemFileEntry {
    return entry.isFile;
}

function isDirectoryEntry(entry: FileSystemEntry): entry is FileSystemDirectoryEntry {
    return entry.isDirectory;
}

function readFile(entry: FileSystemFileEntry): Promise<File> {
    return new Promise<File>((resolve, reject) => entry.file(resolve, reject));
}

/** Every entry of a directory: `readEntries` answers in batches until it answers empty. */
async function readAllDirectoryEntries(directoryReader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
    const entries: FileSystemEntry[] = [];
    try {
        for (;;) {
            const batch = await new Promise<FileSystemEntry[]>((resolve, reject) =>
                directoryReader.readEntries(resolve, reject)
            );
            if (batch.length === 0) break;
            entries.push(...batch);
        }
    } catch (error) {
        console.error('Error reading directory entries:', error);
    }
    return entries;
}

/** Walk a dropped entry recursively, keeping each file's path inside the drop. */
async function processDirectoryEntry(
    directoryEntry: FileSystemEntry,
    basePath = '',
    fileList: File[] = [],
): Promise<File[]> {
    const currentPath = basePath ? `${basePath}/${directoryEntry.name}` : directoryEntry.name;
    try {
        if (isFileEntry(directoryEntry)) {
            const file = await readFile(directoryEntry);
            // Assign webkitRelativePath to preserve folder structure
            Object.defineProperty(file, 'webkitRelativePath', {
                value: currentPath,
                writable: false
            });
            fileList.push(file);
        } else if (isDirectoryEntry(directoryEntry)) {
            const entries = await readAllDirectoryEntries(directoryEntry.createReader());
            for (const entry of entries) {
                await processDirectoryEntry(entry, currentPath, fileList);
            }
        }
    } catch (error) {
        console.error(`Error processing entry at ${currentPath}:`, error);
    }
    return fileList;
}

/** The drop zone's icon, which the upload flow toggles a class on. */
function requireIcon(dropZone: HTMLElement): HTMLElement {
    const icon = dropZone.querySelector<HTMLElement>('.drop-icon');
    if (!icon) throw new Error('Drop zone is missing its .drop-icon');
    return icon;
}

/** The dialog's file picker. Callers look it up by id, which only promises an HTMLElement. */
function requireFileInput(element: HTMLElement): HTMLInputElement {
    if (!(element instanceof HTMLInputElement)) throw new Error('Expected the file <input>');
    return element;
}

// Collect all files from DataTransfer, handling files and directories
async function getAllFilesFromTransfer(dataTransfer: DataTransfer): Promise<File[]> {
    const files: File[] = [];
    const items = Array.from(dataTransfer.items);

    await Promise.all(items.map(async (item) => {
        if (item.kind !== 'file') return;
        const entry = item.webkitGetAsEntry?.();
        try {
            if (entry && isFileEntry(entry)) {
                files.push(await readFile(entry));
            } else if (entry && isDirectoryEntry(entry)) {
                files.push(...await processDirectoryEntry(entry));
            } else {
                const file = item.getAsFile();
                if (file) files.push(file);
            }
        } catch (error) {
            console.warn('Error processing transfer item:', error);
        }
    }));

    // Fallback for browsers with limited API support
    if (files.length === 0 && dataTransfer.files.length > 0) {
        return Array.from(dataTransfer.files);
    }

    return files;
}

// Display file list, including images, archives, and annotations
export function showFileList(
    files: File[],
    listElement: HTMLElement,
    dropIcon: HTMLElement | null,
    compressMsg: HTMLElement,
): void {
    const VALID_EXT = ['.webp', '.jpg', '.jpeg', '.png', '.avif'];
    const COMPRESSED_EXT = ['.zip', '.tar', '.rar'];
    const ANNOTATION_EXT = ['.txt', '.json', '.yaml'];

    listElement.innerHTML = '';
    const hasCompressed = files.some(file =>
        COMPRESSED_EXT.some(ext => file.name.toLowerCase().endsWith(ext))
    );

    const validFiles = files.filter(file => {
        const ext = file.name.toLowerCase().match(/\.[0-9a-z]+$/)?.[0] || '';
        return VALID_EXT.includes(ext) || COMPRESSED_EXT.includes(ext) || ANNOTATION_EXT.includes(ext);
    });

    if (validFiles.length > 0) {
        listElement.style.display = 'block';
        validFiles.forEach(file => {
            const div = document.createElement('div');
            div.textContent = file.webkitRelativePath || file.name;
            listElement.appendChild(div);
        });
        dropIcon?.classList.add('loaded');
        compressMsg.style.display = hasCompressed ? 'block' : 'none';
    } else {
        listElement.style.display = 'none';
        dropIcon?.classList.remove('loaded');
        compressMsg.style.display = 'none';
    }
}

// Initialize drop zone with comprehensive file handling
export function initDropZone(
    dropZone: HTMLElement,
    fileInputElement: HTMLElement,
    fileList: HTMLElement,
    dropIcon: HTMLElement | null,
    compressMsg: HTMLElement,
    progressContainer: HTMLElement,
    submitBtn: HTMLElement | null,
): void {
    const fileInput = requireFileInput(fileInputElement);

    const handleFiles = async (files: File[]) => {
        if (files.length === 0) {
            progressContainer.innerHTML = '<p class="error">No files selected</p>';
            return;
        }
        const dt = new DataTransfer();
        files.forEach(f => dt.items.add(f));
        fileInput.files = dt.files;

        await uploadFilesForProject(
            files,
            fileList,
            dropIcon,
            compressMsg,
            progressContainer,
            submitBtn,
        );
        showFileList(files, fileList, dropIcon, compressMsg);
    };

    dropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropZone.classList.add('dragover');
    });

    dropZone.addEventListener('dragleave', () => {
        dropZone.classList.remove('dragover');
    });

    dropZone.addEventListener('drop', async (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropZone.classList.remove('dragover');

        try {
            const files = await getAllFilesFromTransfer(e.dataTransfer);
            await handleFiles(files);
        } catch (error) {
            console.error('Drop processing error:', error);
            progressContainer.innerHTML = `<p class="error">Failed to process dropped files: ${error.message}</p>`;
        }
    });

    fileInput.addEventListener('change', async () => {
        if (fileInput.files.length > 0) {
            await handleFiles(Array.from(fileInput.files));
        }
    });
}

// Initialize import modal with consistent behavior
export function initImportModal(
    modal: HTMLElement,
    _form: HTMLElement,
    dropZone: HTMLElement,
    fileInputElement: HTMLElement,
    fileList: HTMLElement,
    closeBtn: HTMLElement,
    compressMsg: HTMLElement,
    progressContainer: HTMLElement,
    submitBtn: HTMLElement,
    enableDragDetection = false,
): { reset: () => void; getStoredUploadId: () => string | null } {
    const fileInput = requireFileInput(fileInputElement);
    const modalState: { openedByDrag: boolean; hasDroppedFiles: boolean; dragTimer?: number } = {
        openedByDrag: false,
        hasDroppedFiles: false,
    };

    initDropZone(
        dropZone,
        fileInput,
        fileList,
        requireIcon(dropZone),
        compressMsg,
        progressContainer,
        submitBtn,
    );

    closeBtn.addEventListener('click', () => {
        modal.style.display = 'none';
        resetModalState();
        if (storedUploadId) api.uploads.discard(storedUploadId).catch(() => {});
    });

    if (enableDragDetection) {
        document.addEventListener('dragover', (e) => {
            if (e.dataTransfer.types.includes('Files')) {
                clearTimeout(modalState.dragTimer);
                if (modal.style.display !== 'flex') {
                    modal.style.display = 'flex';
                    dropZone.classList.add('dragover');
                    modalState.openedByDrag = true;
                    modalState.hasDroppedFiles = false;
                    submitBtn.toggleAttribute('disabled', true);
                }
            }
        });

        document.addEventListener('dragleave', (e) => {
            if (e.relatedTarget === null && modalState.openedByDrag && !modalState.hasDroppedFiles) {
                modalState.dragTimer = window.setTimeout(() => {
                    modal.style.display = 'none';
                    resetModalState();
                }, 100);
            }
        });

        document.addEventListener('drop', () => {
            modalState.hasDroppedFiles = true;
        });
    }

    function resetModalState() {
        fileInput.files = new DataTransfer().files;
        storedUploadId = null;
        fileList.innerHTML = '';
        fileList.style.display = 'none';
        requireIcon(dropZone).classList.remove('loaded');
        compressMsg.style.display = 'none';
        progressContainer.innerHTML = '';
        submitBtn.toggleAttribute('disabled', true);
        modalState.openedByDrag = false;
        modalState.hasDroppedFiles = false;
        dropZone.classList.remove('dragover');
    }

    return {
        reset: resetModalState,
        getStoredUploadId: () => storedUploadId
    };
}

// Handle file uploads with progress tracking
async function uploadFilesForProject(
    files: File[],
    fileList: HTMLElement,
    dropIcon: HTMLElement | null,
    compressMsg: HTMLElement,
    progressContainer: HTMLElement,
    submitBtn: HTMLElement | null,
): Promise<void> {
    if (files.length === 0) return;

    submitBtn?.setAttribute('disabled', 'true');
    createProgressBars(files, progressContainer);

    const hideFileList = () => {
        fileList.innerHTML = '';
        fileList.style.display = 'none';
        dropIcon?.classList.remove('loaded');
        compressMsg.style.display = 'none';
    };

    try {
        storedUploadId = await uploadFiles(files, updateProgress);
        hideFileList();
        progressContainer.innerHTML = '<p class="upload-success">Upload complete!</p>';
        submitBtn?.removeAttribute('disabled');
    } catch (error) {
        console.error('Upload failed:', error);
        progressContainer.innerHTML = '<p class="error">Upload failed. Please try again.</p>';
        hideFileList();
        storedUploadId = null;
        submitBtn?.setAttribute('disabled', 'true');
    }
}

function updateProgress(fileProgress: UploadProgress): void {
    fileProgress.forEach(({ uploaded, total }, fileName) => {
        const progressElement = document.getElementById(`progress-${fileName.replace(/\W/g, '_')}`);
        if (progressElement) {
            progressElement.style.width = `${(uploaded / total) * 100}%`;
        }
    });
}

// Create progress bars for uploaded files
function createProgressBars(files: File[], container: HTMLElement): void {
    container.innerHTML = files.map(file => `
        <div class="progress-container">
            <div class="file-progress">${file.webkitRelativePath || file.name}</div>
            <div class="progress-bar">
                <div class="progress" id="progress-${file.name.replace(/\W/g, '_')}"></div>
            </div>
        </div>
    `).join('');
}

export function getStoredUploadId(): string | null {
    return storedUploadId;
}

export function clearStoredData(): void {
    storedUploadId = null;
}
