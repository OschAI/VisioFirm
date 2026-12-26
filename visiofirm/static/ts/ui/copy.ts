import { copyText } from '../core/clipboard.js';
import { notifyError } from './tray.js';

/** Copy `text` and tell with `copied`; says so when it could not be. */
export async function copyFor(text: string, copied: () => void = () => {}): Promise<void> {
    try {
        await copyText(text);
        copied();
    } catch (error) {
        notifyError('Could not copy', error);
    }
}
