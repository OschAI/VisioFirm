/** How the images are shown: the columns, the cards per row, grid or list; and that view kept for the person. */
import { api } from '../../core/api.js';
import { preferences } from '../../core/preferences.js';
import type { GridView } from '../../core/types.js';
import { notifyError, type Note } from '../../ui/tray.js';
import { PROJECT, shownColumns, type GridColumn } from './columns.js';

const SAVE_DELAY_MS = 400;

interface View {
    /** Cards per row; null follows the thumbnail size of the preferences. */
    perRow: number | null;
    /** The columns chosen, in order; empty for the default. */
    chosen: string[];
    /** Those that are shown, the locked ones too. */
    columns: GridColumn[];
    list: boolean;
}

const state: View = { perRow: null, chosen: [], columns: shownColumns([]), list: preferences.browser_layout === 'list' };
export const view: Readonly<View> = state;

let follow: () => void = () => {};
/** Call `listener` when the views must be laid out anew. */
export function followView(listener: () => void): void {
    follow = listener;
}

/** Grid or list: for this visit; the preferences have the one to open with. */
export function showAsList(list: boolean): void {
    state.list = list;
    follow();
}

/** Show the view as it was saved. */
export function takeView({ columns, per_row }: Pick<GridView, 'columns' | 'per_row'>): void {
    Object.assign(state, { chosen: columns, perRow: per_row, columns: shownColumns(columns) });
    follow();
}

/** Show other columns, or another number of cards per row, and keep that. */
export function changeView(change: Partial<Pick<GridView, 'columns' | 'per_row'>>): void {
    takeView({ columns: state.chosen, per_row: state.perRow, ...change });
    keepView(change);
}

let timer = 0;
let unsaved: Partial<GridView> = {};
let failure: Note | null = null;

/** Keep a change of the view for this person; what is not in it stays as the server has it. */
export function keepView(change: Partial<GridView>): void {
    unsaved = { ...unsaved, ...change };
    window.clearTimeout(timer);
    timer = window.setTimeout(() => { void saveView(); }, SAVE_DELAY_MS);
}

async function saveView(): Promise<void> {
    const sent = unsaved;
    unsaved = {};
    failure?.close();
    try {
        await api.images.saveGridView(PROJECT, sent);
    } catch (error) {
        unsaved = { ...sent, ...unsaved };
        failure = notifyError('Could not save your view of the images', error, { retry: () => void saveView() });
    }
}
