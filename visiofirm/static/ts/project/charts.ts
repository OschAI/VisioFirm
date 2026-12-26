/** The charts of a project's overview; Plotly comes with this module, which loads for the first of them. */
import { newPlot } from 'plotly.js-cartesian-dist-min';
import type { Data } from 'plotly.js';

export type Trace = Data;

const LAYOUT = {
    margin: { t: 40, r: 16, b: 40, l: 48 },
    font: { family: 'Inter, sans-serif', size: 12 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
};

export async function draw(element: HTMLElement, data: Trace[], title: string): Promise<void> {
    await newPlot(element, data, { ...LAYOUT, title: { text: title } }, { displayModeBar: false, responsive: true });
}
