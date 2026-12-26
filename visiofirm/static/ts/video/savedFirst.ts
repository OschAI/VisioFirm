/** What goes by the frames as the server has them: it waits for their save, and is not done without. */
import { notify } from '../ui/tray.js';
import { saveFrames } from './saving.js';
import { saidIfLong } from './turns.js';

/** Save the frames first; when they could not all be, say that this was `not` done. */
export async function savedFirst(not: string): Promise<boolean> {
    if (await saidIfLong(saveFrames())) return true;
    notify({ tone: 'warn', title: `${not}: not all frames are saved yet`, body: 'The save chip says why. Try again once they are saved.' });
    return false;
}
