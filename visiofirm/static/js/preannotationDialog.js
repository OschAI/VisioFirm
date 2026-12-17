import { api } from './api.js';
import { plural } from './dom.js';
import { activeTask, activeType, classColors } from './globals.js';
import { describeOpenVocabulary, describePretrained, label, populateModelMenus, pretrainedTitle } from './modelPicker.js';
import { asDecimal, bindSlider } from './slider.js';
import { refreshSelect } from './ui/select.js';
import { followJob, notifyError } from './ui/tray.js';
/**
 * How the tray shows a pre-annotation job: one started here, or one found
 * running when the page loads. `start` starts another run, for Retry and
 * Resume on CPU; a run found running has no request to repeat.
 */
export function preannotationView(page, start, request, model) {
    const again = (changes) => start && request ? () => start({ ...request, ...changes }) : undefined;
    return {
        noun: 'Pre-annotation',
        icon: 'fa-wand-magic-sparkles',
        title: () => (model ? `Pre-annotating with ${model}` : 'Pre-annotating'),
        done: (job) => {
            // The grid's statuses change at once, without a click.
            page.refresh();
            const result = (job.result ?? {});
            const facts = [model ? `With ${model}` : '', result.skipped ? `${plural(result.skipped, 'image')} skipped` : '']
                .filter(Boolean).join(' · ');
            return {
                title: result.predictions !== undefined
                    ? `Added ${plural(result.predictions, 'proposal')} on ${plural(result.processed ?? 0, 'image')}`
                    : 'Pre-annotation finished',
                body: result.processed === 0 && !result.skipped
                    ? 'Every image already has annotations or predictions.' : facts,
                tone: result.skipped ? 'warn' : 'ok',
                actions: result.predictions ? [{ label: 'Review predictions', primary: true, run: page.review }] : [],
            };
        },
        // Images done keep their proposals: another run does the rest.
        failed: (job) => {
            const resume = again({ device: 'cpu' });
            return job.error_code === 'cuda_oom' && resume
                ? [{ label: 'Resume on CPU', primary: true, run: resume }] : [];
        },
        retry: again({}),
    };
}
/**
 * Proposals are for the task being worked on: its classes, and models of its
 * kind (CLIP for an image's class, detectors or segmenters for objects).
 */
export function initPreannotationDialog(projectName, page) {
    const modal = document.getElementById('ai-preannotator-modal');
    const opener = document.getElementById('ai-preannotator-btn');
    const form = document.getElementById('ai-preannotator-form');
    if (!modal || !opener || !form)
        return;
    const q = (selector) => modal.querySelector(selector);
    const modeInput = q('#mode');
    const openSelect = q('#dino-model');
    const pretrainedSelect = q('#custom-model-select');
    const pathInput = q('#model-path-input');
    const deviceInput = q('#processing-unit');
    const threshold = q('#box-threshold');
    const thresholdValue = q('#pa-threshold-value');
    const ocrEngine = q('#ocr-engine');
    const ocrGranularity = q('#ocr-granularity');
    const ocrLanguages = q('#ocr-languages');
    const settingsSection = q('#pa-settings');
    const runButton = q('.pa-btn-primary');
    const runReason = q('#pa-run-reason');
    // The source last picked for objects, kept while an image-class task is worked on.
    let objectSource = 'open';
    let source = modeInput.value === 'clip' ? 'clip' : 'open';
    let classes = [];
    let ocrTask = false;
    /** The active task's classes and kind of model. */
    function forTask() {
        classes = Object.keys(classColors);
        ocrTask = activeType.models === 'ocr';
        const title = q('#pa-pretrained-title');
        if (title)
            title.textContent = pretrainedTitle(activeType.models);
        modal.querySelectorAll('[data-scope]').forEach((section) => {
            const wanted = ocrTask ? 'ocr' : (activeType.perItem ? 'item' : 'object');
            section.hidden = section.dataset.scope !== wanted;
        });
        const poseOnly = activeType.models === 'pose';
        const openCard = q('.pa-source[data-source="open"]');
        if (openCard)
            openCard.hidden = poseOnly;
        if (poseOnly) {
            objectSource = 'pretrained';
            source = 'pretrained';
        }
        if (settingsSection)
            settingsSection.hidden = ocrTask;
        if (ocrTask) {
            modal.querySelectorAll('[data-pane]').forEach((pane) => { pane.hidden = true; });
            const config = activeTask?.config ?? {};
            if (ocrGranularity && typeof config.granularity === 'string')
                ocrGranularity.value = config.granularity;
            if (ocrLanguages)
                ocrLanguages.value = typeof config.language === 'string' ? config.language : 'en';
            source = 'clip';
        }
        if (poseOnly || ocrTask) {
            // The source was settled above.
        }
        else {
            if (source !== 'clip')
                objectSource = source;
            source = activeType.perItem ? 'clip' : objectSource;
        }
        const chips = q('#pa-classes');
        chips.innerHTML = '';
        if (!classes.length) {
            chips.innerHTML = ocrTask
                ? '<span class="pa-empty">No entity classes: lines are labelled "text".</span>'
                : '<span class="pa-empty">This task has no classes yet: add some first.</span>';
        }
        for (const name of classes) {
            const chip = document.createElement('span');
            chip.className = 'pa-class';
            chip.textContent = name;
            if (classColors[name])
                chip.style.setProperty('--dot', classColors[name]);
            chips.appendChild(chip);
        }
    }
    /** The OCR engines the server lists, with their licences; unavailable ones say why. */
    async function populateOcrEngines() {
        if (!ocrEngine)
            return;
        try {
            const catalog = await api.models();
            const engines = catalog.ocr ?? [];
            const options = [new Option('Auto (RapidOCR when installed)', 'auto')];
            for (const spec of engines) {
                const option = new Option(`${spec.label} · ${spec.licence}`, spec.name);
                option.disabled = !spec.available;
                if (!spec.available) {
                    option.dataset.reason = spec.missing.length
                        ? `needs ${spec.missing.join(', ')}` : 'not available on this host';
                }
                options.push(option);
            }
            ocrEngine.replaceChildren(...options);
            ocrEngine.value = 'auto';
            refreshSelect(ocrEngine);
        }
        catch (error) {
            console.error('Could not load the OCR engines:', error);
        }
    }
    // ------------------------------------------------------------ source
    function hint() {
        if (ocrTask)
            return;
        const openHint = q('#pa-open-hint');
        const pretrainedHint = q('#pa-pretrained-hint');
        if (openHint && openSelect)
            openHint.textContent = describeOpenVocabulary(openSelect.value);
        if (pretrainedHint && pretrainedSelect) {
            pretrainedHint.textContent = describePretrained(pretrainedSelect.value, activeType.models);
        }
    }
    function choose(next) {
        source = next;
        modal.querySelectorAll('.pa-source').forEach((card) => {
            const on = card.dataset.source === next;
            card.classList.toggle('active', on);
            card.setAttribute('aria-checked', String(on));
            if (on)
                modeInput.value = card.dataset.mode ?? 'zero-shot';
        });
        modal.querySelectorAll('[data-pane]').forEach((pane) => {
            pane.hidden = ocrTask || pane.dataset.pane !== next;
        });
        if (next === 'custom' && !ocrTask)
            pathInput?.focus();
        validate();
    }
    modal.querySelectorAll('.pa-source').forEach((card) => {
        card.addEventListener('click', () => choose(card.dataset.source));
    });
    openSelect?.addEventListener('change', hint);
    pretrainedSelect?.addEventListener('change', hint);
    pathInput?.addEventListener('input', validate);
    // ------------------------------------------------------------ settings
    bindSlider(threshold, thresholdValue, asDecimal);
    const deviceButtons = modal.querySelectorAll('#pa-device button');
    function setDevice(device) {
        deviceInput.value = device;
        deviceButtons.forEach((b) => b.classList.toggle('active', b.dataset.device === device));
    }
    deviceButtons.forEach((b) => b.addEventListener('click', () => { if (!b.disabled)
        setDevice(b.dataset.device); }));
    function model() {
        if (source === 'open')
            return openSelect?.value ?? 'tiny';
        if (source === 'pretrained')
            return pretrainedSelect?.value ?? '';
        if (source === 'custom')
            return pathInput?.value.trim() ?? '';
        return 'clip';
    }
    function validate() {
        if (ocrTask) {
            runButton.disabled = false;
            runReason.textContent = '';
            return;
        }
        const value = model();
        const ok = classes.length > 0 && (source === 'clip' || (source === 'custom'
            ? /\.pt$/i.test(value) && /^([/~]|[A-Za-z]:[\\/])/.test(value)
            : Boolean(value)));
        runButton.disabled = !ok;
        runReason.textContent = ok ? '' : (source === 'custom'
            ? 'Give the absolute path of a .pt file.' : 'Pick a model.');
    }
    // ------------------------------------------------------------ running
    function modelName(request) {
        if (request.mode === 'ocr') {
            const engine = String(request.engine ?? 'auto');
            if (engine === 'auto')
                return 'OCR';
            const option = ocrEngine?.querySelector(`option[value="${engine}"]`);
            return option?.textContent?.split(' · ')[0] ?? engine;
        }
        if (request.mode === 'clip')
            return 'CLIP';
        const weight = String(request.model);
        return weight.endsWith('.pt') ? weight.split(/[\\/]/).pop() ?? weight : label(weight);
    }
    async function start(request) {
        try {
            const job = await api.predictions.start(projectName, request);
            void followJob(job, preannotationView(page, (next) => void start(next), request, modelName(request)));
        }
        catch (error) {
            notifyError('Could not start pre-annotation', error, { retry: () => void start(request) });
        }
    }
    // ------------------------------------------------------------ open/close
    function close() {
        modal.style.display = 'none';
    }
    q('.pa-close')?.addEventListener('click', close);
    q('.pa-cancel')?.addEventListener('click', close);
    modal.addEventListener('mousedown', (event) => { if (event.target === modal)
        close(); });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && modal.style.display === 'flex')
            close();
    });
    opener.addEventListener('click', async () => {
        modal.style.display = 'flex';
        forTask();
        if (ocrTask)
            await populateOcrEngines();
        else
            await populateModelMenus(activeType.models);
        hint();
        if (ocrTask) {
            validate();
        }
        else {
            choose(source);
        }
        try {
            const devices = await api.devices();
            const gpu = deviceButtons.length ? modal.querySelector('[data-device="cuda"]') : null;
            if (gpu)
                gpu.disabled = !devices.cuda_available;
            q('#cpu-warning').hidden = devices.cuda_available;
            setDevice(devices.cuda_available ? 'cuda' : 'cpu');
        }
        catch (error) {
            console.error('Could not read the devices:', error);
        }
    });
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        close();
        if (ocrTask) {
            const languages = (ocrLanguages?.value ?? '').split(/[\s,]+/).filter(Boolean);
            void start({
                mode: 'ocr',
                engine: ocrEngine?.value ?? 'auto',
                languages: languages.length ? languages : null,
                granularity: ocrGranularity?.value ?? 'line',
                ...(activeTask ? { task: activeTask.key } : {}),
            });
            return;
        }
        void start({
            mode: modeInput.value, model: model(), device: deviceInput.value,
            box_threshold: Number(threshold.value), ...(activeTask ? { task: activeTask.key } : {}),
        });
    });
}
//# sourceMappingURL=preannotationDialog.js.map