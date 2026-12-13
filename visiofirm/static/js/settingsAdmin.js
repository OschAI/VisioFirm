/** Settings > Administration: the install-wide agents switch and the administrators. */
import { assistant, call } from './assistantApi.js';
import { errorText, flash, requireId } from './dom.js';
const toggle = requireId('agents-toggle');
toggle.addEventListener('change', async () => {
    const feedback = requireId('agents-feedback');
    try {
        await assistant.setAgents(toggle.checked);
        flash(feedback, toggle.checked
            ? 'Agents are on: the chat panel and MCP work for everyone with access.'
            : 'Agents are off: no chat panel, and MCP clients are refused, on this whole install.', 'ok');
    }
    catch (error) {
        toggle.checked = !toggle.checked;
        flash(feedback, errorText(error), 'error');
    }
});
const admins = requireId('admins-form');
admins.addEventListener('submit', async (event) => {
    event.preventDefault();
    const feedback = requireId('admins-feedback');
    const userIds = new FormData(admins).getAll('admin').map(Number);
    try {
        await call('PUT', '/admin/settings/admins', { user_ids: userIds });
        flash(feedback, 'Administrators saved.', 'ok');
    }
    catch (error) {
        flash(feedback, errorText(error), 'error');
    }
});
//# sourceMappingURL=settingsAdmin.js.map