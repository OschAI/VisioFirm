/**
 * Calendar days. A day is the person's own, so a request that names days also
 * names the browser's time zone, and the server counts from its midnights.
 */

/** The browser's IANA time zone, such as Europe/Paris. */
export const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

/** A local day as YYYY-MM-DD. */
export function dayIso(date: Date): string {
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${date.getFullYear()}-${month}-${day}`;
}

/** The local midnight of a YYYY-MM-DD text (a time after it is ignored), or undefined. */
export function parseDay(text: unknown): Date | undefined {
    if (typeof text !== 'string') return undefined;
    const [year, month, day] = text.slice(0, 10).split('-').map(Number);
    return year && month && day ? new Date(year, month - 1, day) : undefined;
}
