/** A terminal window on the stage, in which VisioFirm's own command line runs for real. */
import { execFile } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { masked } from './hidden.mjs';
import { PYTHON, environment } from './servers.mjs';

const STYLE = `
    body { margin: 0; height: 100vh; display: grid; place-items: center; background: radial-gradient(circle at 30% 20%, #1e293b, #0b1120 70%); }
    .window { width: 1120px; height: 580px; margin-bottom: 60px; border-radius: 12px; overflow: hidden; box-shadow: 0 30px 80px rgba(0, 0, 0, .55); background: #0f172a; }
    .bar { height: 36px; line-height: 36px; text-align: center; background: #1e293b; color: #94a3b8; font: 14px/36px system-ui, sans-serif; }
    pre { margin: 0; padding: 18px 22px; height: 508px; overflow: hidden; font: 18px/1.5 Menlo, 'DejaVu Sans Mono', monospace; color: #cbd5e1; white-space: pre-wrap; }
    pre b { color: #f8fafc; font-weight: 500; } pre u { color: #4ade80; text-decoration: none; }
    #vf-cursor, #vf-ripple { display: none !important; }`;

/** What can be typed, and what Python runs for it: also where they are not installed as commands. */
const PROGRAMS = {
    visiofirm: ['-c', 'import sys; from visiofirm.cli import main; sys.argv[0] = "visiofirm"; sys.exit(main())'],
    'visiofirm-mcp': ['-m', 'visiofirm_mcp'],
    'mcp-call': [join(import.meta.dirname, 'mcp_call.py')],
};

export class Terminal {
    /** What is typed runs as `who`, in a home folder of its own. */
    constructor(s, who) {
        this.s = s;
        this.home = this.folder = join(s.seed.home, 'agents');
        mkdirSync(this.home, { recursive: true });
        this.env = {
            ...environment(s.seed.home), HOME: this.home, PATH: '/usr/bin:/bin', // not the programs of whoever records
            VISIOFIRM_CACHE_DIR: join(this.home, 'cache'), VISIOFIRM_URL: s.seed.base, VISIOFIRM_API_KEY: s.seed.keys[who], COLUMNS: '92', NO_COLOR: '1',
        };
    }

    async open(title) {
        const { page } = this.s;
        await page.goto('about:blank');
        await page.setContent(`<!doctype html><title>Terminal</title><style>${STYLE}</style><div class="window"><div class="bar"></div><pre></pre></div>`);
        await page.locator('.bar').evaluate((bar, text) => { bar.textContent = text; }, title);
        await this.s.dress();
    }

    /** Type a command, run it, and show what it said. `expected` is in what it says. */
    async run(line, expected) {
        await this.#write('$ ', 'u');
        for (const letter of line) {
            await this.#write(letter, 'b');
            await this.s.hold(26);
        }
        await this.s.hold(350);
        const [command, ...given] = line.match(/"[^"]*"|'[^']*'|\S+/g).map((word) => word.replace(/^(["'])(.*)\1$/, '$2'));
        let said = '';
        if (command === 'cd') this.folder = join(this.folder, given[0]);
        else said = (await promisify(execFile)(PYTHON, [...PROGRAMS[command], ...given], { env: this.env, cwd: this.folder })).stdout.trimEnd();
        if (expected && !expected.test(said)) throw new Error(`${line} said: ${said}`);
        // The throwaway folder is of no use to a viewer, and a key is for nobody to see.
        const short = masked(said);
        await this.#write(short ? `\n${short}\n\n` : '\n', 'span');
        await this.s.hold(700);
    }

    #write(text, tag) {
        return this.s.page.locator('pre').evaluate((screen, [more, name]) => {
            const last = screen.lastElementChild;
            if (last?.localName === name) last.textContent += more;
            else screen.append(Object.assign(document.createElement(name), { textContent: more }));
            screen.scrollTop = screen.scrollHeight;
        }, [text, tag]);
    }
}
