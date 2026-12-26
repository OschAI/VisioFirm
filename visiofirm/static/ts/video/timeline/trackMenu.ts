/** What can be done with a whole track, from its name on the timeline: split it, merge it into another, give it another class, delete it. */
import { h, menuKeys, plural } from '../../core/dom.js';
import { placeNear } from '../../core/place.js';
import { vfChoose, type Choice } from '../../ui/dialog.js';
import { frameNumber } from '../state/clip.js';
import { inView } from '../state/frames.js';
import { tasks } from '../state/page.js';
import { deleteTrack, mergeTracks, reclassTrack, splitTrack } from '../trackEdits.js';
import { nameOf, type TrackRow } from './layout.js';

const menu = h('div', { class: 'vv-track-menu', role: 'menu', popover: 'auto' });
document.body.append(menu);
menuKeys(menu, () => menu.hidePopover());

/** An entry; one that cannot be used now says why, and stays in reach of the keyboard. */
function entry(text: string, why: string, run: () => void): HTMLElement {
    return h('button', {
        type: 'button', role: 'menuitem', 'aria-disabled': why ? 'true' : false,
        onclick: () => {
            if (why) return;
            menu.hidePopover();
            run();
        },
    }, text, why ? h('small', {}, why) : null);
}

async function chooseClass(row: TrackRow, classes: readonly string[]): Promise<void> {
    const name = nameOf(row);
    const label = await vfChoose({
        title: `Another class for ${name}`, body: `It is of the class “${row.label}”. The class you pick goes to ${row.frames.length === 1 ? 'its 1 object' : `all its ${plural(row.frames.length, 'object')}, one on each frame`}.`,
        label: 'Class', choices: classes.map((value) => ({ value, text: value })), confirm: 'Change class',
    });
    if (label !== null) await reclassTrack(row, name, label);
}

/** The tracks this one can go into, those first that have no frame in common with it. */
function targetsOf(row: TrackRow, others: readonly TrackRow[]): Choice[] {
    const own = new Set(row.frames);
    return others.map((other) => ({ other, shared: other.frames.filter((frame) => own.has(frame)).length }))
        .sort((a, b) => a.shared - b.shared)
        .map(({ other, shared }) => ({
            value: String(other.trackId), text: nameOf(other),
            why: shared ? `both are on ${plural(shared, 'frame')}` : undefined,
        }));
}

async function chooseTrack(row: TrackRow, others: readonly TrackRow[], choices: Choice[]): Promise<void> {
    const name = nameOf(row);
    const id = await vfChoose({
        title: `Merge ${name} into another track`, body: 'They become one object, with the number and the values of the track you pick, and those that only this one has.',
        label: 'Track', choices, confirm: 'Merge',
    });
    const into = others.find(({ trackId }) => String(trackId) === id);
    if (into) await mergeTracks(row, name, into, nameOf(into));
}

/** Open the menu of a track beside its name; `all` are the tracks there are. */
export function openTrackMenu(anchor: HTMLElement, row: TrackRow, all: readonly TrackRow[]): void {
    const [at, first, last] = [inView.index, row.frames[0], row.frames.at(-1) ?? 0];
    const classes = (tasks.find((task) => task.classes.includes(row.label))?.classes ?? []).filter((name) => name !== row.label);
    const others = all.filter((other) => other.trackId !== row.trackId && other.label === row.label && other.kind === row.kind);
    const choices = targetsOf(row, others);
    menu.setAttribute('aria-label', nameOf(row));
    menu.replaceChildren(
        entry(`Split at frame ${frameNumber(at)}`, at > first && at <= last ? '' : `Go to a frame after its first one, ${frameNumber(first)}, and up to ${frameNumber(last)}`,
            () => void splitTrack(row, nameOf(row), at)),
        entry('Merge into another track…', !others.length ? `There is no other track of ${row.label}`
            : choices.every(({ why }) => why) ? `Every other track of ${row.label} has a frame in common with it` : '',
            () => void chooseTrack(row, others, choices)),
        entry('Give it another class…', classes.length ? '' : 'The task has no other class', () => void chooseClass(row, classes)),
        entry('Delete the track', '', () => void deleteTrack(row, nameOf(row))));
    menu.showPopover();
    placeNear(menu, anchor, 'top', 4, 'start');
    menu.querySelector('button')?.focus();
}
