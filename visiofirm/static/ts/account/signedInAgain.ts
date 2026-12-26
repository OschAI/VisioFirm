/** Signed in for a page in another tab: tell it. */
import { SIGN_INS } from './signIns.js';

new BroadcastChannel(SIGN_INS).postMessage(null);
