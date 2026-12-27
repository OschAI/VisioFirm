/**
 * Personal display preferences (``visiofirm.schemas.Preferences``).
 *
 * The page carries them from the server, so the first frame is already drawn
 * with them. A change is shown at once, saved through the API, and passed to
 * every other open VisioFirm tab: an editor open beside the settings page
 * follows it without a reload.
 */

import { call } from './api.js';
import { readConfig } from './dom.js';
import { showTheme, type Theme } from './theme.js';

export interface Preferences {
    annotation_opacity: number;
    annotation_thickness: number;
    prediction_opacity: number;
    prediction_thickness: number;
    prediction_outline: 'dashed' | 'dotted' | 'solid';
    show_labels: boolean;
    show_confidence: boolean;
    label_font_size: number;
    handle_size: number;
    crosshair: boolean;
    dim_unselected: boolean;
    initial_zoom: 'fit' | 'actual';
    autosave: boolean;
    confirm_delete: boolean;
    theme: Theme;
    browser_layout: 'grid' | 'list';
    thumbnail_size: 'small' | 'medium' | 'large';
    /** The workspace the dashboard shows and new projects go to; null for all. */
    workspace: string | null;
    /** A new account has not been offered a guided tour yet. */
    offer_tour: boolean;
    /** The guided tours started, by name. */
    tours_seen: string[];
}

export let preferences = readConfig<Preferences>('vf-preferences');
showTheme(preferences.theme);

const listeners: Array<() => void> = [];
const channel = new BroadcastChannel('vf-preferences');

function apply(next: Preferences): void {
    preferences = next;
    showTheme(next.theme);
    for (const listener of listeners) listener();
}

channel.addEventListener('message', (event: MessageEvent<Preferences>) => apply(event.data));

/** Called after every change, from this tab or another. */
export function onPreferencesChange(listener: () => void): void {
    listeners.push(listener);
}

/** Show a change now, without saving it: a slider being dragged. */
export function previewPreferences(changes: Partial<Preferences>): void {
    apply({ ...preferences, ...changes });
}

export async function savePreferences(changes: Partial<Preferences>): Promise<void> {
    const saved = await call<Preferences>('PATCH', '/me/preferences', changes);
    apply(saved);
    channel.postMessage(saved);
}

export async function resetPreferences(): Promise<void> {
    const saved = await call<Preferences>('DELETE', '/me/preferences');
    apply(saved);
    channel.postMessage(saved);
}
