export default {
    id: 'admin',
    title: 'The admin console',
    description: 'See the whole install at a glance: people, projects, storage, who may join, and who did what.',
    projects: ['survey', 'street', 'animals'],
    async run(s) {
        const part = (name) => s.link(name, s.page.getByRole('navigation', { name: 'Admin console' }));
        const heading = (name) => s.page.getByRole('heading', { name, level: 1 });
        await s.as('iris');
        await s.open('/dashboard/', '.project-card');
        await s.card('For whoever looks after the server');
        await s.say('An administrator finds the <b>Admin console</b> in the menu.');
        await s.click(s.button('Menu'), { settle: 600 });
        await s.follow(s.link(/Admin console/), heading('Overview'));
        await s.say('The overview has the figures of the whole install, and what needs attention.');
        s.still();
        await s.hold(2500);
        await s.follow(part('Users'), heading('Users'));
        await s.say('<b>Users</b> lists every account: last seen, two-step sign-in, and what it owns.');
        await s.hold(2000);
        await s.follow(part('Access & sign-up'), heading('Access & sign-up'));
        await s.say('Who may join? Open to all, by invitation only, or closed.');
        await s.click(s.page.getByRole('radio', { name: /^Invite only/ }));
        await s.hold(1500);
        await s.follow(part('Agents & MCP'), heading('Agents & MCP'));
        await s.say('One switch turns off the assistant and every agent, for everybody.');
        await s.spot(s.page.getByText('Agents and MCP enabled'), 1500);
        await s.follow(part('Audit log'), heading('Audit log'));
        await s.say('The <b>audit log</b> keeps who did what, and when. The change from before is there too.');
        await s.hold(2500);
    },
};
