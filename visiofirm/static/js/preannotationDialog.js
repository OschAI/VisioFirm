import { api, waitForJob } from './api.js';
import { classColors } from './globals.js';
import { describeOpenVocabulary, describePretrained, populateModelMenus, pretrainedTitle } from './modelPicker.js';
export function initPreannotationDialog(projectName, setupType, classes, onDone) {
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
    const runButton = q('.pa-btn-primary');
    const progress = q('#pa-progress');
    const progressFill = q('#pa-progress-fill');
    const progressText = q('#pa-progress-text');
    let source = modeInput.value === 'clip' ? 'clip' : 'open';
    let running = false;
    const title = q('#pa-pretrained-title');
    if (title)
        title.textContent = pretrainedTitle(setupType);
    // ------------------------------------------------------------ classes
    const chips = q('#pa-classes');
    chips.innerHTML = '';
    if (!classes.length) {
        chips.innerHTML = '<span class="pa-empty">This project has no classes yet: add some first.</span>';
    }
    for (const name of classes) {
        const chip = document.createElement('span');
        chip.className = 'pa-class';
        chip.textContent = name;
        if (classColors[name])
            chip.style.setProperty('--dot', classColors[name]);
        chips.appendChild(chip);
    }
    // ------------------------------------------------------------ source
    function hint() {
        const openHint = q('#pa-open-hint');
        const pretrainedHint = q('#pa-pretrained-hint');
        if (openHint && openSelect)
            openHint.textContent = describeOpenVocabulary(openSelect.value);
        if (pretrainedHint && pretrainedSelect) {
            pretrainedHint.textContent = describePretrained(pretrainedSelect.value, setupType);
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
            pane.hidden = pane.dataset.pane !== next;
        });
        if (next === 'custom')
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
    const showThreshold = () => { thresholdValue.textContent = Number(threshold.value).toFixed(2); };
    threshold.addEventListener('input', showThreshold);
    showThreshold();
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
        if (running)
            return;
        const value = model();
        const ok = classes.length > 0 && (source === 'clip' || (source === 'custom'
            ? /\.pt$/i.test(value) && /^([/~]|[A-Za-z]:[\\/])/.test(value)
            : Boolean(value)));
        runButton.disabled = !ok;
        runButton.title = ok ? '' : (source === 'custom'
            ? 'Give the absolute path of a .pt file' : 'Pick a model');
    }
    // ------------------------------------------------------------ progress
    function showProgress(job) {
        running = Boolean(job && (job.state === 'pending' || job.state === 'running'));
        progress.hidden = !job;
        runButton.disabled = running;
        runButton.querySelector('span').textContent = running ? 'Running…' : 'Run pre-annotation';
        modal.querySelectorAll('.pa-source, .pa-select, .pa-input, .pa-range')
            .forEach((el) => { el.disabled = running; });
        if (!job)
            return;
        progressFill.style.width = `${Math.max(2, job.progress)}%`;
        // Until the first image is done the job is loading the model, which
        // is most of the wait for a small set.
        progressText.textContent = job.state === 'pending' || (!job.detail && job.progress === 0)
            ? 'Loading the model…'
            : `${Math.round(job.progress)}% · ${job.detail ?? ''}`;
        if (!running)
            validate();
    }
    async function follow(jobId) {
        const final = await waitForJob(jobId, showProgress);
        showProgress(null);
        if (final.state === 'completed') {
            const result = (final.result ?? {});
            close();
            onDone(result.predictions !== undefined
                ? `Pre-annotation added ${result.predictions} proposals on ${result.processed} images`
                : 'Pre-annotation completed');
            setTimeout(() => location.reload(), 3000);
        }
        else {
            progress.hidden = false;
            progressFill.style.width = '100%';
            progressFill.style.background = 'var(--vf-danger)';
            progressText.textContent = `Pre-annotation ${final.state}: ${final.detail ?? 'no detail'}`;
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
        progressFill.style.background = '';
        await populateModelMenus(setupType);
        hint();
        choose(source);
        try {
            const devices = await api.devices();
            const gpu = deviceButtons.length ? modal.querySelector('[data-device="cuda"]') : null;
            if (gpu)
                gpu.disabled = !devices.cuda_available;
            q('#cpu-warning').hidden = devices.cuda_available;
            if (!running)
                setDevice(devices.cuda_available ? 'cuda' : 'cpu');
            // A run started before the dialog was opened is still a job on
            // the server: show its progress instead of an idle form.
            const active = (await api.jobs.list()).find((job) => job.kind === 'preannotate'
                && (job.state === 'pending' || job.state === 'running'));
            if (active && !running) {
                showProgress(active);
                void follow(active.id);
            }
        }
        catch (error) {
            console.error('Could not read devices or jobs:', error);
        }
    });
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (running)
            return;
        showProgress({ id: '', kind: 'preannotate', state: 'pending', progress: 0, detail: null, result: null });
        try {
            const job = await api.predictions.start(projectName, {
                mode: modeInput.value, model: model(), device: deviceInput.value,
                box_threshold: Number(threshold.value),
            });
            await follow(job.id);
        }
        catch (error) {
            showProgress(null);
            progress.hidden = false;
            progressFill.style.width = '100%';
            progressFill.style.background = 'var(--vf-danger)';
            progressText.textContent = `Could not start: ${error.message}`;
        }
    });
}
//# sourceMappingURL=preannotationDialog.js.map