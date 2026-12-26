/** The settings that are plain forms: general, pre-annotation, several annotators and the team's workflow. */
import { call } from '../../core/api.js';
import { byId, errorText, queryAll, requireId, requireQuery, setPicked } from '../../core/dom.js';
import { initSelects } from '../../ui/select.js';
import { asPercent, bindSlider, type SliderFormat } from '../../ui/slider.js';
import { savedNote, saveForm } from './cards.js';
import { base, opened, type ProjectSettings, type WorkflowSettings } from './state.js';

const patch = (changes: Record<string, unknown>): Promise<ProjectSettings> => call<ProjectSettings>('PATCH', `${base}/settings`, changes);

function bindSliders(form: HTMLFormElement, format: (name: string) => SliderFormat): void {
    for (const input of queryAll<HTMLInputElement>('.vf-slider', form)) {
        bindSlider(input, requireQuery('output', input.parentElement ?? form), format(input.name));
    }
}

function initGeneral(): void {
    const form = requireId<HTMLFormElement>('general-form');
    const read = () => {
        const data = new FormData(form);
        return Object.fromEntries(['name', 'description', 'labeling_guide'].map((name) => [name, String(data.get(name))]));
    };
    saveForm(form, 'general-feedback', read, async (values) => {
        const { name } = await patch(values);
        const title = requireQuery('.vf-settings-nav__title');
        title.textContent = name;
        title.dataset.tip = name;
    });
}

function initPreannotation(): void {
    const form = requireId<HTMLFormElement>('preannotation-form');
    initSelects(form);
    bindSliders(form, () => asPercent);
    const read = () => {
        const data = new FormData(form);
        return {
            box_threshold: Number(data.get('box_threshold')),
            review_threshold: Number(data.get('review_threshold')),
            reveal: String(data.get('reveal') ?? 'always'),
        };
    };
    saveForm(form, 'preannotation-feedback', read, async (preannotation) => { await patch({ preannotation }); });
}

/** Blind mode, saved as it is switched. */
function initAnnotators(form: HTMLFormElement): void {
    const blind = requireQuery<HTMLInputElement>('input[name="blind"]', form);
    const feedback = requireId('annotators-feedback');
    blind.addEventListener('change', async () => {
        const wanted = blind.checked;
        blind.disabled = true;
        try {
            await patch({ annotators: { blind: wanted } });
            savedNote(feedback);
        } catch (error) {
            blind.checked = !wanted;
            feedback.textContent = errorText(error);
        } finally {
            blind.disabled = false;
        }
    });
}

/** The answers a workflow setting has, as its buttons name them. */
const REVIEW: ReadonlyArray<WorkflowSettings['review']> = ['off', 'sample', 'all'];
const SKIP: ReadonlyArray<WorkflowSettings['skip']> = ['requeue', 'others', 'ignore'];
const REJECT: ReadonlyArray<WorkflowSettings['reject']> = ['same', 'others', 'none'];

function initWorkflow(form: HTMLFormElement): void {
    const { review, skip, reject } = opened.workflow;
    const picked = { review, skip, reject };
    const show = (): void => {
        for (const [field, value] of Object.entries(picked)) {
            for (const button of queryAll(`[data-field="${field}"] [data-value]`, form)) setPicked(button, button.dataset.value === value);
        }
        requireQuery('[data-shown-when="review=sample"]', form).hidden = picked.review !== 'sample';
    };
    for (const group of queryAll('[data-field]', form)) {
        for (const button of queryAll('[data-value]', group)) {
            button.addEventListener('click', () => {
                const { value } = button.dataset;
                const { field } = group.dataset;
                if (field === 'review') picked.review = REVIEW.find((one) => one === value) ?? picked.review;
                if (field === 'skip') picked.skip = SKIP.find((one) => one === value) ?? picked.skip;
                if (field === 'reject') picked.reject = REJECT.find((one) => one === value) ?? picked.reject;
                show();
            });
        }
    }
    bindSliders(form, (name) => (name === 'review_sample' ? (value) => `${value}%` : String));
    show();
    const read = (): WorkflowSettings => {
        const data = new FormData(form);
        const limit = String(data.get('task_limit') ?? '').trim();
        return {
            ...picked,
            overlap: Number(data.get('overlap') ?? 1),
            review_sample: Number(data.get('review_sample')),
            self_review: data.has('self_review'),
            skip_comment: data.has('skip_comment'),
            task_limit: limit ? Number(limit) : null,
        };
    };
    saveForm(form, 'workflow-feedback', read, async (workflow) => { await patch({ workflow }); });
}

export function initForms(): void {
    initGeneral();
    initPreannotation();
    // Only a shared project has these cards: a personal one has a single annotator.
    const annotators = byId<HTMLFormElement>('annotators-form');
    if (annotators) initAnnotators(annotators);
    const workflow = byId<HTMLFormElement>('workflow-form');
    if (workflow) initWorkflow(workflow);
}
