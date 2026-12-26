/** What every page has once someone is signed in: error reports, signing in again, a newer server, the workspace switcher, sharing, the tours and the assistant. */
import '../core/errorReporter.js';
import '../account/signedOut.js';
import '../account/workspaceSwitcher.js';
import '../account/share.js';
import { initTours } from '../tour/launcher.js';
import '../assistant/panel.js';
import '../ui/updated.js';

const tours = document.getElementById('vf-tutorial');
if (tours) initTours(tours);
