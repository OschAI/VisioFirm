/**
 * How the account signs in: password, sessions, two-step codes, passkeys and
 * access tokens, plus the two passkey ceremonies.
 *
 * Passkeys use the browser's own WebAuthn JSON helpers
 * (`PublicKeyCredential.parse*OptionsFromJSON` and `credential.toJSON()`), so
 * the server's options go in and the signed answer comes out with no
 * hand-written base64 conversions.
 */
import { request } from './api.js';
import { call } from './assistantApi.js';
export const account = {
    changePassword: (current_password, new_password) => call('POST', '/me/password', { current_password, new_password }),
    sessions: () => call('GET', '/me/sessions'),
    signOut: (id) => call('DELETE', `/me/sessions/${id}`),
    signOutOthers: () => call('POST', '/me/sessions/revoke-others'),
    twoFactor: () => call('GET', '/me/2fa'),
    enrol: () => call('POST', '/me/2fa/enrol'),
    confirm: (code) => call('POST', '/me/2fa/confirm', { code }),
    newRecoveryCodes: (password) => call('POST', '/me/2fa/recovery-codes', { password }),
    disableTwoFactor: (password) => call('POST', '/me/2fa/disable', { password }),
    passkeys: () => call('GET', '/me/passkeys'),
    renamePasskey: (id, name) => call('PATCH', `/me/passkeys/${id}`, { name }),
    removePasskey: (id) => call('DELETE', `/me/passkeys/${id}`),
    tokens: () => call('GET', '/me/tokens'),
    createToken: (body) => call('POST', '/me/tokens', body),
    revokeToken: (id) => call('DELETE', `/me/tokens/${id}`),
    rotateApiKey: () => call('POST', '/me/api-key'),
};
/**
 * Whether passkeys work at this address: a secure context (HTTPS, or
 * localhost) reached by a domain name. WebAuthn refuses IP addresses.
 */
export function passkeysSupported() {
    const byAddress = /^[\d.]+$/.test(location.hostname) || location.hostname.includes(':') || location.hostname.startsWith('[');
    return window.isSecureContext && !byAddress && typeof PublicKeyCredential !== 'undefined'
        && typeof PublicKeyCredential.parseCreationOptionsFromJSON === 'function';
}
/** Create a passkey on this device and register it with the account. */
export async function addPasskey(name) {
    const options = await call('POST', '/me/passkeys/options');
    const credential = await navigator.credentials.create({
        publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options),
    });
    if (!(credential instanceof PublicKeyCredential))
        throw new Error('No passkey was created');
    return call('POST', '/me/passkeys', { credential: JSON.stringify(credential.toJSON()), name });
}
/** Sign in with any passkey saved for this site; resolves to the page to open next. */
export async function signInWithPasskey(next) {
    const options = await request('POST', '/passkey/options', { root: '/auth' });
    const credential = await navigator.credentials.get({
        publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options),
    });
    if (!(credential instanceof PublicKeyCredential))
        throw new Error('No passkey was chosen');
    const { redirect } = await request('POST', '/passkey', {
        root: '/auth', json: { credential: JSON.stringify(credential.toJSON()), next },
    });
    return redirect;
}
//# sourceMappingURL=account.js.map