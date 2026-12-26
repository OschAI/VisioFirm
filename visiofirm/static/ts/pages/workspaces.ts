/** Settings > Workspaces. */
import { requireId } from '../core/dom.js';
import { mountWorkspaces } from '../account/organisations.js';

const root = requireId('workspaces');
void mountWorkspaces(root, root.dataset.username ?? '');
