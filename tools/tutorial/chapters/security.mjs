import { createHmac } from 'node:crypto';
import { PASSWORD } from '../stage.mjs';

const DIGITS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';

/** What an authenticator app shows for a secret, `later` steps of 30 seconds from now. */
function code(secret, later = 0) {
    const bits = [...secret.replace(/[^A-Z2-7]/g, '')].map((one) => DIGITS.indexOf(one).toString(2).padStart(5, '0')).join('');
    const counter = Buffer.alloc(8);
    counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + later));
    const hash = createHmac('sha1', Buffer.from(bits.match(/.{8}/g).map((byte) => parseInt(byte, 2)))).update(counter).digest();
    return String((hash.readUInt32BE(hash.at(-1) & 15) & 0x7fffffff) % 1e6).padStart(6, '0');
}

/** Chrome's virtual authenticator, in place of a fingerprint reader. */
async function fingerprintReader(s) {
    const browser = await s.page.context().newCDPSession(s.page);
    await browser.send('WebAuthn.enable');
    await browser.send('WebAuthn.addVirtualAuthenticator', {
        options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
    });
}

export default {
    id: 'security',
    title: 'Secure your account',
    description: 'Sign in with a passkey, add a second step after the password, and make tokens for scripts.',
    projects: ['survey'],
    host: 'localhost', // a passkey belongs to a name, not to an IP address
    async run(s) {
        const region = (name) => s.page.getByRole('region', { name });
        await fingerprintReader(s);
        await s.as('noah');
        await s.open('/settings/security', region(/Passkeys/));
        await s.card('Passkeys, a second step, and tokens');
        await s.say('A <b>passkey</b> signs you in with a fingerprint, a face or the PIN of your device.');
        await s.scroll(region(/Passkeys/));
        await s.type(s.field('Passkey name'), 'Work laptop', { delay: 60 });
        await s.click(s.button('Add a passkey'));
        await s.sees(region(/Passkeys/).getByText('Work laptop', { exact: true }));
        await s.hold(900);
        await s.say('<b>Two-step sign-in</b> asks for a code from your phone after the password.');
        await s.scroll(region(/Two-step/));
        await s.click(s.button('Set up an authenticator app'));
        const secret = await (await s.sees('[data-testid="totp-secret"]')).textContent();
        await s.scroll(region(/Two-step/));
        await s.say('Scan the picture with the app, then type the code that it shows.');
        await s.type('#twofactor input[name="code"]', code(secret), { delay: 110 });
        await s.click('#twofactor button[type="submit"]');
        await s.scroll('[data-testid="recovery-codes"]');
        await s.say('Keep the recovery codes: each one works once if the phone is lost.');
        s.still();
        await s.hold(1500);
        await s.say('From now on, the password alone is not enough.');
        await s.page.context().clearCookies();
        await s.open('/auth/login', '#passkey-sign-in');
        await s.type('input[name="identifier"]', 'noah', { delay: 60 });
        await s.type('input[name="password"]', PASSWORD, { delay: 40 });
        await s.follow('button[type="submit"]', 'input[name="code"]');
        await s.type('input[name="code"]', code(secret, 1), { delay: 110 }); // the first code cannot be used again
        await s.follow('button[type="submit"]', '.project-card');
        await s.open('/settings/security', region(/Access tokens/));
        await s.say('A script gets a <b>token</b>, not your password. This one can only read.');
        const tokens = region(/Access tokens/);
        await s.scroll(tokens);
        await s.type(s.field('Name', tokens), 'Nightly export', { delay: 50 });
        await s.pick(tokens.getByRole('combobox', { name: 'Access' }), /read/i);
        await s.click(s.button('Create token'));
        await s.sees('#token-created input');
        await s.say('It is shown once, and you can revoke it here.', { all: true });
    },
};
