export default {
    id: 'mcp',
    title: 'Your own agent, over MCP',
    description: 'Connect Cursor, Codex, Claude Code or another agent to VisioFirm, with a token of its own.',
    projects: ['survey'],
    async run(s) {
        await s.as('iris');
        await s.open('/settings/assistant', s.page.getByRole('region', { name: /use your own agent/ }));
        await s.card('For the agent that you already use');
        await s.say('An agent such as Codex, Cursor or Claude Code can use VisioFirm over <b>MCP</b>.');
        const part = s.page.getByRole('region', { name: /use your own agent/ });
        await s.scroll(part);
        await s.click(part.locator('label:has(#mcp-toggle)'), { settle: 600 });
        await s.sees('#mcp-body .vf-client');
        await s.say('Switched on, it looks for the agents on this computer. Here it finds two.');
        await s.scroll('#mcp-body');
        await s.hold(1500);
        await s.say('<b>Connect</b> writes the settings of the agent, with a token of its own.');
        const cursor = s.page.locator('.vf-client', { hasText: 'Cursor' });
        await s.scroll(cursor);
        await s.click(s.button('Connect', cursor));
        await s.sees('#mcp-feedback .vf-flash');
        s.still();
        await s.scroll('#mcp-feedback');
        await s.hold(1500);
        await s.say('For an agent on another computer, copy the settings from here.');
        await s.click(s.button(/configuration snippets/i));
        const codex = s.page.locator('details', { hasText: 'Codex' }).first();
        await s.scroll(codex);
        await s.click(codex.locator('summary'));
        await s.hold(1800);
        await s.say('Its token is listed under <b>Security</b>. Revoke it, and only that agent is out.');
        await s.open('/settings/security', s.page.getByRole('region', { name: /Access tokens/ }));
        await s.scroll(s.page.getByRole('region', { name: /Access tokens/ }));
        await s.spot(s.page.getByText('MCP: Cursor').first(), 1800);
    },
};
