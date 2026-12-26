/** What the page is of, as the server wrote it: it never changes. */
import { annotationTypeUI } from '../../core/annotypes/registry.js';
import { classColour, setCurrentStyleConfig } from '../../core/annotypes/styles.js';
import { readConfig } from '../../core/dom.js';
import type { AppConfig, ClassSchema } from '../../core/types.js';

export const config = readConfig<AppConfig>();
export const { projectName, tasks } = config;
export const classes = config.classes ?? [];
export const writable = config.canWrite !== false;

// A video project has the one task that is drawn: boxes, outlines or a skeleton, tracked from frame to frame.
const drawn = tasks[0]?.type ?? 'box';
export const outlines = annotationTypeUI(drawn).shape === 'polygon';
export const posed = drawn === 'keypoints';

setCurrentStyleConfig(config.annotationStyleConfig, classes);
const colours = new Map(classes.map((name) => [name, classColour(name)]));

/** A class's colour, or `otherwise` for one the project no longer has. */
export const colourOf = (label: string, otherwise: string): string => colours.get(label) ?? otherwise;

/** The attributes and skeleton of a class. */
export const schemaOf = (label: string): ClassSchema | undefined =>
    tasks.map((task) => task.class_schemas?.[label]).find((schema) => schema !== undefined);
