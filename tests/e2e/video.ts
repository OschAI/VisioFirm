/**
 * What the browser suites and the tutorials reach of the video editor, as
 * /dev/js/video.js of their servers; `editor.ts` is the same for images.
 */
import { trail } from '../../visiofirm/static/ts/video/draw/canvas.js';
import { itemStore } from '../../visiofirm/static/ts/video/items/store.js';
import { video } from '../../visiofirm/static/ts/video/picture.js';
import { clip } from '../../visiofirm/static/ts/video/state/clip.js';
import { annotationsChanged, inView } from '../../visiofirm/static/ts/video/state/frames.js';
import { range } from '../../visiofirm/static/ts/video/state/range.js';
import { select, selection } from '../../visiofirm/static/ts/video/state/selection.js';
import { inHand } from '../../visiofirm/static/ts/video/state/tool.js';
import { trackOf } from '../../visiofirm/static/ts/video/state/tracks.js';
import { canvas, grid, viewport } from '../../visiofirm/static/ts/video/state/view.js';
import { laneBoundaries } from '../../visiofirm/static/ts/video/timeline/boundary.js';
import { canvas as timeline, scale, xOf } from '../../visiofirm/static/ts/video/timeline/scale.js';

export const editor = {
    canvas, viewport, timeline, video,
    /** The id of the open video; null before the first. */
    get id() { return clip.id; },
    get frames() { return clip.frames; },
    /** The shown frame, by its index. */
    get index() { return inView.index; },
    get annotations() { return inView.annotations; },
    /** Those of every frame. */
    get all() { return inView.all; },
    /** How many frames are edited since the last save. */
    get unsaved() { return inView.unsaved.size; },
    get selected() { return selection.annotation; },
    /** The attributes of the track of the selected object. */
    get trackValues() { return selection.annotation && (trackOf(selection.annotation)?.attributes ?? {}); },
    get className() { return selection.className; },
    get tool() { return inHand.tool; },
    /** The shape being drawn. */
    get draft() { return inHand.draft; },
    get range() { return range.selected; },
    get timelineZoom() { return scale.zoom; },
    get gridShown() { return grid.shown; },
    /** Where a frame begins on the timeline. */
    placeOf: xOf,
    /** What is marked on the timeline, and how many fields the video has. */
    get events() { return itemStore.events; },
    get segments() { return itemStore.segments; },
    get fields() { return itemStore.loaded ? itemStore.fields.length : 0; },

    select, annotationsChanged, laneBoundaries,
    /** The poses of the frames before that are drawn behind the selected one. */
    trail,
};
