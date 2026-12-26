/**
 * How the account signs in: password, sessions, two-step codes, passkeys and
 * access tokens, plus the two passkey ceremonies.
 *
 * Passkeys use the browser's own WebAuthn JSON helpers
 * (`PublicKeyCredential.parse*OptionsFromJSON` and `credential.toJSON()`), so
 * the server's options go in and the signed answer comes out with no
 * hand-written base64 conversions.
 */

import { call, request } from '../core/api.js';
import type { Token } from '../core/types.js';

export type TokenScope = 'read' | 'write' | 'review' | 'admin';

export interface SessionInfo {
    id: number;
    method: 'password' | 'passkey' | 'sso';
    ip: string | null;
    user_agent: string | null;
    created_at: string;
    last_seen_at: string;
    expires_at: string;
    current: boolean;
}

export interface TwoFactorStatus {
    enabled: boolean;
    recovery_codes_left: number;
}

export interface TwoFactorEnrolment {
    secret: string;
    uri: string;
    qr_svg: string;
}

export interface PasskeyInfo {
    id: number;
    name: string;
    created_at: string;
    last_used_at: string | null;
}

export interface NewToken {
    name: string;
    expires_in_days: number | null;
    scopes: TokenScope[];
    projects: string[] | null;
}

export const account = {
    changePassword: (current_password: string, new_password: string) =>
        call<void>('POST', '/me/password', { current_password, new_password }),

    sessions: () => call<SessionInfo[]>('GET', '/me/sessions'),
    signOut: (id: number) => call<void>('DELETE', `/me/sessions/${id}`),
    signOutOthers: () => call<{ revoked: number }>('POST', '/me/sessions/revoke-others'),

    twoFactor: () => call<TwoFactorStatus>('GET', '/me/2fa'),
    enrol: () => call<TwoFactorEnrolment>('POST', '/me/2fa/enrol'),
    confirm: (code: string) => call<{ codes: string[] }>('POST', '/me/2fa/confirm', { code }),
    newRecoveryCodes: (password: string) => call<{ codes: string[] }>('POST', '/me/2fa/recovery-codes', { password }),
    disableTwoFactor: (password: string) => call<TwoFactorStatus>('POST', '/me/2fa/disable', { password }),

    passkeys: () => call<PasskeyInfo[]>('GET', '/me/passkeys'),
    renamePasskey: (id: number, name: string) => call<void>('PATCH', `/me/passkeys/${id}`, { name }),
    removePasskey: (id: number) => call<void>('DELETE', `/me/passkeys/${id}`),

    tokens: () => call<Token[]>('GET', '/me/tokens'),
    createToken: (body: NewToken) => call<Token & { token: string }>('POST', '/me/tokens', body),
    revokeToken: (id: number) => call<Token>('DELETE', `/me/tokens/${id}`),

    rotateApiKey: () => call<{ api_key: string }>('POST', '/me/api-key'),
};

/**
 * Whether passkeys work at this address: a secure context (HTTPS, or
 * localhost) reached by a domain name. WebAuthn refuses IP addresses.
 */
export function passkeysSupported(): boolean {
    const byAddress = /^[\d.]+$/.test(location.hostname) || location.hostname.includes(':') || location.hostname.startsWith('[');
    return window.isSecureContext && !byAddress && typeof PublicKeyCredential !== 'undefined'
        && typeof PublicKeyCredential.parseCreationOptionsFromJSON === 'function';
}

/** Create a passkey on this device and register it with the account. */
export async function addPasskey(name: string): Promise<PasskeyInfo> {
    const options = await call<PublicKeyCredentialCreationOptionsJSON>('POST', '/me/passkeys/options');
    const credential = await navigator.credentials.create({
        publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options),
    });
    if (!(credential instanceof PublicKeyCredential)) throw new Error('No passkey was created');
    return call<PasskeyInfo>('POST', '/me/passkeys', { credential: JSON.stringify(credential.toJSON()), name });
}

/** Sign in with any passkey saved for this site; resolves to the page to open next. */
export async function signInWithPasskey(next: string): Promise<string> {
    const options = await request<PublicKeyCredentialRequestOptionsJSON>('POST', '/passkey/options', { root: '/auth' });
    const credential = await navigator.credentials.get({
        publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options),
    });
    if (!(credential instanceof PublicKeyCredential)) throw new Error('No passkey was chosen');
    const { redirect } = await request<{ redirect: string }>('POST', '/passkey', {
        root: '/auth', json: { credential: JSON.stringify(credential.toJSON()), next },
    });
    return redirect;
}
