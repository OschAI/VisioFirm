/** What an export will hold, as the server counts it, and the switch for the images nobody annotated. */
import { api } from '../../core/api.js';
import { errorText, plural, requireId } from '../../core/dom.js';
import { latest } from '../../core/latest.js';
import type { ExportContents } from '../../core/types.js';
import { selectedImageUrls } from '../../project/browser/selection.js';
import { projectName } from '../state/page.js';

/** "18 not annotated"; `annotated` and `empty` only when there are any. */
function parts({ annotated, empty, unannotated }: ExportContents): string {
    const said: Array<[number, string]> = [[annotated, 'annotated'], [empty, 'approved as empty'], [unannotated, 'not annotated']];
    return said.filter(([count]) => count).map(([count, what]) => `${count.toLocaleString()} ${what}`).join(', ');
}

function sentence(contents: ExportContents, selected: boolean): string {
    const total = contents.images + contents.left_out;
    const all = `${total.toLocaleString()} ${selected ? 'selected ' : ''}image${total === 1 ? '' : 's'}`;
    if (!contents.images) return `None of the ${all} is annotated or approved as empty yet: there is nothing to export.`;
    const only = selected ? '' : ' Select some first to export only those.';
    return `Exports ${contents.images.toLocaleString()} of ${all}: ${parts(contents)}.${only}`;
}

export interface Scope {
    /** Count again: for another selection, or another format, as some hold every image. */
    count(format: string | null): void;
    /** What was counted last; null while it is counted, or when that failed. */
    contents(): ExportContents | null;
    unannotated(): boolean;
    reset(): void;
}

/** `changed` is told when there is another count, or none for now. */
export function initScope(changed: () => void): Scope {
    const said = requireId('export-scope');
    const wanted = requireId<HTMLInputElement>('export-unannotated');
    const counts = latest();
    let found: ExportContents | null = null;
    let format: string | null = null;

    async function count(): Promise<void> {
        const isLatest = counts.begin();
        const images = selectedImageUrls();
        found = null;
        changed();
        try {
            const contents = await api.projects.exportContents(projectName, {
                format, images: images.length ? images : undefined, unannotated: wanted.checked,
            });
            if (!isLatest()) return;
            found = contents;
            said.textContent = sentence(contents, images.length > 0);
            const others = contents.left_out || contents.unannotated;
            requireId('export-unannotated-row').hidden = !others || (contents.unannotated > 0 && !wanted.checked);
            requireId('export-unannotated-label').textContent = `Also ${plural(others, 'image')} not annotated yet, without annotations`;
        } catch (error) {
            if (!isLatest()) return;
            said.textContent = `Could not count the images: ${errorText(error)}`;
        }
        changed();
    }

    wanted.addEventListener('change', () => void count());
    return {
        count(next) {
            format = next;
            void count();
        },
        contents: () => found,
        unannotated: () => wanted.checked,
        reset() {
            wanted.checked = false;
            requireId('export-unannotated-row').hidden = true;
            said.textContent = 'Counting the images…';
        },
    };
}
