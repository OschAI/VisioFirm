/** The second step of the Export dialog: into which sets the images are split, and in what shares. */
import { queryAll, requireId } from '../../core/dom.js';
import { bindSlider, setSlider } from '../../ui/slider.js';
import { setStepper } from '../../ui/stepper.js';

const SETS = ['train', 'test', 'val'] as const;
type SetName = typeof SETS[number];

/** What the server splits by. */
export interface Split {
    choices: string[];
    ratios: Record<string, number>;
}

const START: Readonly<Record<SetName, number>> = { train: 70, test: 15, val: 15 };
const ONLY_TRAIN: Readonly<Record<SetName, number>> = { train: 100, test: 0, val: 0 };

/** The split's controls; `allow` is told whether the shares add up, so the export may start. */
export function initSplit(allow: (complete: boolean) => void): { reset(): void; chosen(): Split } {
    const enabled = requireId<HTMLInputElement>('enable-splitting');
    const boxes = queryAll<HTMLInputElement>('input[name="split"]');
    let ratios: Record<SetName, number> = { ...START };

    const picked = (): SetName[] => SETS.filter((set) => boxes.some((box) => box.value === set && box.checked));

    const showRatios = (): void => {
        for (const set of SETS) {
            setSlider(requireId<HTMLInputElement>(`${set}-ratio`), ratios[set]);
            setStepper(requireId<HTMLInputElement>(`${set}-ratio-value`), ratios[set]);
        }
    };

    /** Only the shares of the sets picked can be set. */
    const showControls = (): void => {
        const sets: readonly string[] = ['train', ...picked()];
        for (const control of queryAll('.ratio-control')) {
            control.hidden = !enabled.checked || !sets.includes(control.dataset.split ?? '');
        }
    };

    /** Add the shares up; one set alone takes everything. */
    const addUp = (): void => {
        const sets = picked();
        // Without a split the shares stay as they are, for when it is wanted again.
        if (enabled.checked && sets.length === 1 && sets[0] === 'train') {
            ratios = { ...ONLY_TRAIN };
            showRatios();
        }
        const total = enabled.checked ? sets.reduce((sum, set) => sum + ratios[set], 0) : 100;
        requireId('ratio-total-value').textContent = String(total);
        requireId('ratio-error').hidden = total === 100;
        allow(total === 100);
    };

    const unlock = (): void => {
        for (const box of boxes) box.disabled = box.value === 'train' || !enabled.checked;
    };

    enabled.addEventListener('change', () => {
        unlock();
        showControls();
        addUp();
    });
    for (const box of boxes) {
        box.addEventListener('change', () => {
            showControls();
            addUp();
        });
    }
    for (const set of SETS) {
        const slider = requireId<HTMLInputElement>(`${set}-ratio`);
        const number = requireId<HTMLInputElement>(`${set}-ratio-value`);
        // The number beside each slider is its value, and can be typed in.
        bindSlider(slider);
        slider.addEventListener('input', () => {
            ratios[set] = parseInt(slider.value, 10);
            setStepper(number, ratios[set]);
            addUp();
        });
        number.addEventListener('input', () => {
            ratios[set] = parseInt(number.value, 10);
            setSlider(slider, ratios[set]);
            addUp();
        });
    }

    return {
        reset() {
            enabled.checked = false; // a few images split in three leave the training set empty
            for (const box of boxes) box.checked = true;
            unlock();
            ratios = { ...START };
            showRatios();
            showControls();
            addUp();
        },
        chosen() {
            const sets = enabled.checked ? picked() : [];
            if (!sets.length || (sets.length === 1 && sets[0] === 'train')) return { choices: ['train'], ratios: { train: 100 } };
            return { choices: sets, ratios: Object.fromEntries(sets.map((set) => [set, ratios[set]])) };
        },
    };
}
