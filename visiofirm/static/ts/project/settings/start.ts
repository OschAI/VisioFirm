/**
 * A project's settings page: general details, tasks and fields, classes,
 * annotation layout, pre-annotation defaults, the team's workflow, webhooks
 * and the Danger zone.
 *
 * Everything goes through ``/api/v1/projects/{name}``: the page holds no rule
 * the API does not also enforce.
 */
import { requireId } from '../../core/dom.js';
import { initProjectSchema } from '../schema/builder.js';
import { readSchema } from '../schema/saving.js';
import { hasUnsavedSchema } from '../schema/state.js';
import { mountWebhooks } from '../webhooks.js';
import { watchUnsaved } from './cards.js';
import { initClasses, renderClasses } from './classes.js';
import { askFirst, initDanger } from './danger.js';
import { initForms } from './forms.js';
import { initLayout, renderLayout } from './layout.js';
import { initNav } from './nav.js';
import { opened, takeTasks } from './state.js';
import { initTaskSettings, reloadTaskSettings } from './taskList.js';

const { project, media } = opened;
const isOpen = (id: string): boolean => !requireId(id).closest('fieldset')?.disabled;
const writer = isOpen('general-form');
const administers = isOpen('task-list');

initNav();
initForms();
initClasses();
initLayout(renderClasses);
initDanger();
initTaskSettings({
    project, media, writer: administers,
    askFirst: (action) => void askFirst(action),
    changed: (tasks) => {
        void readSchema();
        // Shown already: a name being typed in the list stays.
        if (!takeTasks(tasks)) return;
        renderClasses();
        renderLayout();
    },
});
initProjectSchema({ project, media, writer: administers, onSaved: () => void reloadTaskSettings() });
watchUnsaved(hasUnsavedSchema);
void mountWebhooks(requireId('webhooks-panel'), { scope: 'project', project, writer, watchUnsaved });
