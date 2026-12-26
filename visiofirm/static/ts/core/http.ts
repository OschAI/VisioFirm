/** Requests to the server: the API's paths and errors, and asking again when it is busy. */
import { ApiError, recordRequest, reportFailedRequest } from './errorReporter.js';
import { cameBack, isSignedOut, maySend, pageUser } from './session.js';
import { compareVersion } from './version.js';

/** What every path of the API is under. */
export const BASE = '/api/v1';

export type QueryValue = string | number | boolean | undefined | null | readonly string[];

export interface RequestOptions {
    json?: unknown;
    form?: FormData;
    query?: Record<string, QueryValue>;
    signal?: AbortSignal;
    headers?: Record<string, string>;
    /** The request still leaves when the page is going away. */
    keepalive?: boolean;
    /**
     * How long the server may be silent, in ms, for what other work waits for: then this fails with
     * {@link NO_ANSWER}. Without it a request takes as long as the browser lets it.
     */
    limit?: number;
    /** What ``path`` is under; the sign-in routes sit outside the API. */
    root?: string;
}

/** The body of every error the API answers. */
interface ErrorEnvelope {
    error?: string;
    detail?: string;
    context?: Record<string, unknown>;
    incident?: string;
    request_id?: string;
}

/** How long a save, and what one waits for, is itself waited for. */
export const ANSWER_MS = 30_000;
/** The same for all the objects of a video: a million take the server half a minute to put together. */
export const LONG_ANSWER_MS = 120_000;
/** The code of the error for a server that was silent for so long. */
export const NO_ANSWER = 'no_answer';
/** And for a session that ended, when the person did not sign in again. */
export const SIGNED_OUT = 'signed_out';
/** What the server says of a session that ended, and of a page of somebody else than who is signed in now. */
const FOR_SESSION = ['unauthenticated', 'another_account'];
/** The least a connection is taken to send in a millisecond: what is large may take longer to leave. */
const SENT_PER_MS = 50;

/** Ask, and have all of the answer, without the server being silent for longer than `limit`. */
async function inTime(limit: number, ask: (signal: AbortSignal) => Promise<Response>, given?: AbortSignal): Promise<Response> {
    const late = new AbortController();
    let timer = 0;
    const wait = (): void => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => late.abort(), limit);
    };
    wait();
    try {
        const response = await ask(given ? AbortSignal.any([given, late.signal]) : late.signal);
        const body = response.clone().body?.getReader();
        while (body && !(await body.read()).done) wait();
        return response;
    } catch (error) {
        if (!late.signal.aborted) throw error;
        throw new ApiError(`The server has not answered for ${Math.round(limit / 1000)} seconds`, 408, NO_ANSWER, null, null, {});
    } finally {
        window.clearTimeout(timer);
    }
}

/** How often a busy server is asked again before its answer is shown. */
const BUSY_RETRIES = 3;

/**
 * Ask again when the server says it is busy and for how long (a 503 with
 * Retry-After, as when another change holds the database). A POST is left to
 * its caller: part of it may have been done.
 */
async function patiently(ask: () => Promise<Response>, method: string): Promise<Response> {
    for (let attempt = 0; ; attempt++) {
        const response = await ask();
        const wait = Number(response.headers.get('Retry-After') ?? NaN);
        if (response.status !== 503 || method === 'POST' || attempt === BUSY_RETRIES || !(wait <= 30)) return response;
        await new Promise((resolve) => window.setTimeout(resolve, wait * 1000));
    }
}

const signedOut = (): ApiError =>
    new ApiError('You are signed out. Sign in again to go on.', 401, SIGNED_OUT, null, null, {});

/**
 * Raise the server's message rather than a bare status code, as an {@link ApiError}. When the session has
 * ended, this waits until the person has signed in again.
 */
export async function send(method: string, path: string, options: RequestOptions = {}, isSecond = false): Promise<Response> {
    if (isSignedOut() && !await maySend()) throw signedOut();
    const asked = (options.root ?? BASE) + path;
    const url = new URL(asked, window.location.origin);
    // A part that the browser folded, as "..": this would be asked of something else, a project instead of its class.
    if (url.pathname !== asked.split(/[?#]/, 1)[0]) throw new Error(`“${asked}” is not an address: nothing was sent.`);
    for (const [key, value] of Object.entries(options.query ?? {})) {
        if (value === undefined || value === null) continue;
        if (Array.isArray(value)) {
            for (const part of value) url.searchParams.append(key, String(part));
        } else {
            url.searchParams.set(key, String(value));
        }
    }

    const init: RequestInit = { method, headers: { ...pageUser, ...options.headers }, keepalive: options.keepalive };
    if (options.json !== undefined) {
        init.headers = { ...init.headers, 'Content-Type': 'application/json' };
        init.body = JSON.stringify(options.json);
    } else if (options.form !== undefined) {
        init.body = options.form;
    }

    const response = await patiently(() => {
        const started = performance.now();
        const ask = (signal?: AbortSignal): Promise<Response> => fetch(url, { ...init, signal }).then((answer) => {
            recordRequest(method, url.pathname, answer.status, performance.now() - started);
            compareVersion(answer);
            return answer;
        });
        const size = typeof init.body === 'string' ? init.body.length : 0;
        return options.limit ? inTime(options.limit + size / SENT_PER_MS, ask, options.signal) : ask(options.signal);
    }, method);
    if (response.ok) return response;
    let body: ErrorEnvelope = {};
    try {
        body = (await response.json()) as ErrorEnvelope;
    } catch {
        // A non-JSON error body (a proxy's page) still leaves the status text worth reporting.
    }
    // Refused before anything was done, so also a POST can be made again. Once: the person may be back since.
    if (response.status === 401 && FOR_SESSION.includes(body.error ?? 'unauthenticated')) {
        if (await cameBack(!isSecond)) return send(method, path, options, true);
        if (isSignedOut()) throw signedOut();
    }
    const error = new ApiError(
        body.detail || response.statusText, response.status, body.error ?? null,
        body.request_id ?? response.headers.get('X-Request-ID'), body.incident ?? null, body.context ?? {},
    );
    if (response.status >= 500) reportFailedRequest(error, method, url.pathname);
    throw error;
}

export async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const response = await send(method, path, options);
    return response.status === 204 ? (null as T) : (response.json() as Promise<T>);
}

/** A JSON request to the API; failures raise the server's own message. */
export function call<T>(method: string, path: string, body?: unknown, query?: RequestOptions['query']): Promise<T> {
    return request<T>(method, path, { json: body, query });
}
