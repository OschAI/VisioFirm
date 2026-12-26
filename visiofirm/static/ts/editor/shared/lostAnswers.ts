/**
 * Saves whose answer was lost: the server may have stored them, and then
 * refuses the next one for a change that is the page's own. The frames of a
 * video, which change in more ways, have `video/state/versions` for this.
 */
import { isStale, retryable } from './saves.js';

/** By item, the content of each save that was sent and not answered since the last that was. */
const unanswered = new Map<string, string[]>();

/** What the server has of an item, and how the page takes it as what its next save is over. */
interface There {
    content: string;
    adopt: () => void;
}

/** The page takes in what the server has: what is there after that is somebody else's, whatever was once sent from here. */
export const forgetLost = (key: string): void => void unanswered.delete(key);

/** Make a save of `content`; one refused for an earlier save of this page is made again, over that. */
export async function overOwn<T>(key: string, content: () => string, save: () => Promise<T>, read: () => Promise<There>): Promise<T> {
    for (;;) {
        try {
            const answer = await save();
            unanswered.delete(key);
            return answer;
        } catch (error) {
            const sent = unanswered.get(key) ?? [];
            if (retryable(error)) unanswered.set(key, [...new Set([...sent, content()])]);
            if (!isStale(error) || !sent.length) throw error;
            const there = await read();
            if (!sent.includes(there.content)) throw error;
            unanswered.delete(key);
            there.adopt();
        }
    }
}
