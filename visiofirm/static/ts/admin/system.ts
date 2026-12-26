/** The server, its disk, its models and its jobs. */
import { formatBytes, h, requireId } from '../core/dom.js';
import { shares } from './charts.js';
import { head, kv, panel, pill, table } from './parts.js';
import { get, type Section } from './requests.js';
import type { Live, Storage } from './types.js';

export const system: Section = async (main) => {
    const [storage, live] = await Promise.all([get<Storage>('/storage'), get<Live>('/live')]);
    const root = requireId('admin-console');
    const other = Math.max(0, storage.total_bytes - storage.projects_bytes - storage.weights_bytes);
    main.replaceChildren(
        head('System & storage', 'The server, its disk, its models and its jobs.'),
        h('div', { class: 'adm-row3' },
            panel('Server', null, kv([
                ['Version', root.dataset.version ?? ''],
                ['Database', `${root.dataset.database ?? ''}${storage.database_bytes !== null ? ` · ${formatBytes(storage.database_bytes)}` : ''}`],
                ['Signed-in sessions', String(live.sessions)],
            ])),
            panel('Disk', null, ...shares([
                { name: 'Project data', org: null, bytes: storage.projects_bytes },
                { name: 'Model weights', org: null, bytes: storage.weights_bytes },
                { name: 'Database, uploads & cache', org: null, bytes: other },
                { name: 'Free', org: null, bytes: storage.free_bytes },
            ])),
            panel('Models', null, kv([
                ['Click model', live.segmenter_loaded ? pill('loaded', 'ok') : pill('not loaded')],
                ...live.weights.map((w): [string, string | Node] => [w.name, `${formatBytes(w.bytes)} on disk`]),
            ]))),
        h('h2', { class: 'adm-h2' }, 'Background jobs'),
        table(['Job', 'Kind', 'State', 'Progress', 'Started by'], live.jobs.map((j) => [
            j.id.slice(0, 8), j.kind, j.state, `${Math.round(j.progress)}%`, j.owner ?? 'system',
        ]), 'No job running.'),
        h('h2', { class: 'adm-h2' }, 'Storage by project'),
        table(['Project', 'Workspace', 'Storage'], storage.by_project.map((p) => [p.name, p.org ?? '', formatBytes(p.bytes)]), 'No project yet.'),
    );
};
