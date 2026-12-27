/**
 * Browser error capture: what went wrong in this page, reported to the server as an incident.
 *
 * Uncaught errors, rejected promises, server failures (5xx) and images that
 * reached the page but would not decode are posted to `/api/v1/client-errors`,
 * with the last 20 breadcrumbs (API calls with status and time, editor actions,
 * page loads). At most ten reports a minute leave a page, and each distinct
 * error once. A 5xx the server already filed only adds the breadcrumbs to the
 * server's own incident. Nothing goes anywhere but this VisioFirm server.
 *
 * For feedback UI: `reportError(error, context)` files an error and resolves
 * to its incident id; `incidentRef(error)` gives the incident and request ids
 * of a failed API call, to show with a copy button.
 */
import { pageUser } from './session.js';

export type CrumbKind = 'api' | 'action' | 'nav';

interface Crumb {
    ts: string;
    kind: CrumbKind;
    message: string;
    status?: number;
    ms?: number;
}

type ReportKind = 'error' | 'rejection' | 'http' | 'image';

interface Report {
    kind: ReportKind;
    name: string;
    message: string;
    stack: string | null;
    page: string;
    request_id?: string | null;
    method?: string;
    url?: string;
    status?: number;
    breadcrumbs: Crumb[];
}

/** What the caller was doing when it failed, e.g. `{ action: 'save annotations' }`. */
export interface ErrorContext {
    action?: string;
}

/** The ids to quote for a failed request: the incident an administrator sees, and the request's own. */
export interface IncidentRef {
    incident: string | null;
    requestId: string | null;
}

/** A refused or failed API call, with the server's error envelope. */
export class ApiError extends Error {
    constructor(
        message: string,
        readonly status: number,
        readonly code: string | null,
        readonly requestId: string | null,
        readonly incident: string | null,
        readonly context: Record<string, unknown>,
    ) {
        super(message);
        this.name = 'ApiError';
    }
}

const ENDPOINT = '/api/v1/client-errors';
const RING = 20;
const PER_MINUTE = 10;

const crumbs: Crumb[] = [];
const sentAt: number[] = [];
const reported = new Set<string>();

// Path segments after these name a project, a file, a person...: the crumb keeps only their place.
const NAMED = /\/(projects|images|videos|frames|orgs|members|invitations|uploads|jobs|users|tokens|scenes|annotation|video|incidents)\/[^/?#]+/g;

/** `/api/v1/projects/Cars/images/a.jpg` becomes `/api/v1/projects/{…}/images/{…}`. */
export function templatePath(path: string): string {
    return path.split(/[?#]/)[0].replace(NAMED, '/$1/{…}');
}

/** Remember something the person did, to tell what led to an error. */
export function breadcrumb(kind: CrumbKind, message: string, extra: { status?: number; ms?: number } = {}): void {
    crumbs.push({ ts: new Date().toISOString(), kind, message: message.slice(0, 300), ...extra });
    if (crumbs.length > RING) crumbs.shift();
}

/** Called by http.ts for every request it makes. */
export function recordRequest(method: string, path: string, status: number, ms: number): void {
    breadcrumb('api', `${method} ${templatePath(path)}`, { status, ms: Math.round(ms) });
}

export function incidentRef(error: unknown): IncidentRef {
    // Someone else's change in between is no fault: there is nothing to quote to an administrator.
    return error instanceof ApiError && error.status !== 412
        ? { incident: error.incident, requestId: error.requestId }
        : { incident: null, requestId: null };
}

function allowed(key: string): boolean {
    const now = Date.now();
    while (sentAt.length && now - sentAt[0] > 60_000) sentAt.shift();
    if (reported.has(key) || sentAt.length >= PER_MINUTE) return false;
    reported.add(key);
    sentAt.push(now);
    return true;
}

async function send(report: Omit<Report, 'page' | 'breadcrumbs'>): Promise<string | null> {
    // One report per distinct error; each failed request is its own, so every one adds its breadcrumbs.
    const where = report.kind === 'http' ? report.request_id ?? `${report.method} ${report.url}` : (report.stack ?? '').split('\n')[1] ?? '';
    const key = `${report.kind}|${report.name}|${report.message}|${where}`;
    if (!allowed(key)) return null;
    const body: Report = { ...report, page: location.pathname, breadcrumbs: [...crumbs] };
    try {
        // keepalive: the report still leaves when the error is the page going away.
        const response = await fetch(ENDPOINT, {
            method: 'POST',
            headers: { ...pageUser, 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
            keepalive: true,
        });
        if (!response.ok) return null;
        const answer = (await response.json()) as { incident: string };
        return answer.incident;
    } catch {
        return null;  // offline or signed out: nothing more to do
    }
}

/** A server failure http.ts met: the server's incident gets the breadcrumbs, or a gateway error is filed. */
export function reportFailedRequest(error: ApiError, method: string, path: string): void {
    void send({
        kind: 'http', name: `HTTP ${error.status}`, message: error.message, stack: null,
        request_id: error.requestId, method, url: path, status: error.status,
    });
}

/**
 * File an error the page caught itself; resolves to the incident's id, or null
 * when nothing was filed (a refusal such as a 404 is not an incident).
 */
export async function reportError(error: unknown, context: ErrorContext = {}): Promise<string | null> {
    if (context.action) breadcrumb('action', context.action);
    if (error instanceof ApiError) return error.status >= 500 ? error.incident : null;
    const failure = error instanceof Error ? error : new Error(String(error));
    return send({ kind: 'error', name: failure.name, message: failure.message, stack: failure.stack ?? null });
}

async function brokenImage(image: HTMLImageElement): Promise<void> {
    const source = new URL(image.currentSrc || image.src, location.href);
    if (source.origin !== location.origin) return;
    // A missing file is a 404 the server answered; only a file that arrived and still failed is a bug.
    const response = await fetch(source, { cache: 'force-cache' }).catch((): null => null);
    if (!response?.ok || !(await response.blob()).size) return;
    const extension = source.pathname.split('.').pop()?.toLowerCase() ?? 'image';
    void send({ kind: 'image', name: 'ImageDecodeError', message: `A .${extension} image could not be decoded`, stack: null });
}

window.addEventListener('error', (event) => {
    if (event.target instanceof HTMLImageElement) {
        void brokenImage(event.target);
        return;
    }
    // Said when a size changed again while it was told of: the next refresh tells it, and nothing is lost.
    if (!(event instanceof ErrorEvent) || event.message.startsWith('ResizeObserver loop')) return;
    const failure = event.error instanceof Error ? event.error : null;
    void send({
        kind: 'error', name: failure?.name ?? 'Error', message: failure?.message ?? event.message,
        stack: failure?.stack ?? `at ${event.filename}:${event.lineno}:${event.colno}`,
    });
}, true);  // capture: an image's error event does not bubble

window.addEventListener('unhandledrejection', (event) => {
    const reason: unknown = event.reason;
    if (reason instanceof ApiError) return;  // already handled where the request failed
    const failure = reason instanceof Error ? reason : new Error(String(reason));
    void send({ kind: 'rejection', name: failure.name, message: failure.message, stack: failure.stack ?? null });
});

breadcrumb('nav', `open ${templatePath(location.pathname)}`);
