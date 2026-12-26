import { annotations, openImages } from '../editing.mjs';
import { until } from '../stage.mjs';
import { Terminal } from '../terminal.mjs';

const PICTURE = 'street-12.jpg';

export default {
    id: 'codex',
    title: 'Codex, in the terminal',
    description: 'Register VisioFirm with Codex, and see what one call of an agent does.',
    projects: ['survey'],
    async run(s) {
        const terminal = new Terminal(s, 'iris');
        await terminal.open('City Survey');
        await s.card('VisioFirm for a coding agent');
        await s.say('<b>visiofirm-mcp</b> connects agents to VisioFirm. It knows how each one is set up.');
        await terminal.run('visiofirm-mcp install codex --launcher uvx --dry-run', /codex mcp add/);
        await s.say('This is what it would run for Codex. Leave out <b>--dry-run</b>, and it does.');
        await s.hold(1200);
        await s.say('No agent runs in this film. We make a call that one would make, through the same server.');
        const call = JSON.stringify({ project: 'City_Survey', image: PICTURE, classes: ['car', 'bus'], save_as_predictions: true });
        await s.takes('the tool answers', async () => { await terminal.run(`mcp-call detect '${call}'`, /found/); return true; });
        s.still();
        await s.say('The tool <b>detect</b> ran a detector on the server, and saved what it found.', { all: true });
        await s.as('iris');
        await openImages(s, 'City_Survey', PICTURE);
        await until('they are in the editor', async () => (await annotations(s, true)).length > 0);
        await s.say('In VisioFirm they wait as suggestions, for a person to accept or reject.', { all: true });
        await s.hold(900);
    },
};
