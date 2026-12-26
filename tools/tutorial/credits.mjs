/** Which pictures a film shows, and the page that says whose they are: CREDITS.md, beside index.json. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const { previews, pictures } = JSON.parse(readFileSync(join(import.meta.dirname, 'pictures.json'), 'utf8'));
const CLIP = 'car-park.mp4';
const DRAWN = /^harbour-\d\.png$|^showroom\.ply$/;

/** The pictures behind an address that a page loaded. `names` has what a project calls a photograph. */
export function picturesOf(url, names) {
    const path = decodeURIComponent(new URL(url).pathname);
    const [, preview] = path.match(/\/static\/img\/(\w+)_logo\.mp4$/) ?? [];
    if (preview) return previews[preview] ?? [];
    const [, name] = path.match(/\/(?:images|videos|scenes)\/([^/]+\.(?:jpg|png|mp4|ply))(?:\/|$)/) ?? [];
    return name && !DRAWN.test(name) ? [names[name] ?? name] : [];
}

/** The page of credits for the films listed in index.json. */
export function credits(films) {
    const shownIn = (name) => films.filter((one) => one.pictures.includes(name)).map((one) => one.id).join(', ');
    const unknown = films.flatMap((one) => one.pictures).filter((name) => name !== CLIP && !pictures[name]);
    if (unknown.length) throw new Error(`Pictures without a known licence: ${unknown.join(', ')}`);
    const row = (...cells) => `| ${cells.map((cell) => String(cell).replaceAll('|', '\\|')).join(' | ')} |`;
    const rows = Object.entries(pictures).filter(([name]) => shownIn(name)).map(([name, one]) => row(
        name, `[${one.title}](${one.page})`, one.author, '[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)', one.blur.length ? 'yes' : 'no', shownIn(name),
    ));
    const clip = shownIn(CLIP) && `## The clip

${row('File', 'Source', 'Author', 'Licence', 'Films')}
${row('---', '---', '---', '---', '---')}
${row(CLIP, '[car-detection.mp4](https://github.com/intel-iot-devkit/sample-videos), seconds 13.6 to 19.2, number plates blurred', 'Intel Corporation', '[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)', shownIn(CLIP))}
`;
    return `# Credits

Every picture in the films, who made it, under which licence, and the films in which it is loaded, also as a
thumbnail. A page that shows a film has to give the credit of its pictures: this list, or a link to it, is enough.

## Photographs

From Flickr, found through the [COCO](https://cocodataset.org) 2017 set. The licence was read on each photograph's own
page in December 2026. Changed: scaled down, annotations drawn on them, and number plates and faces blurred where the
table says so. The authors have nothing to do with VisioFirm and do not endorse it.

${row('File', 'Photograph', 'Author', 'Licence', 'Blurred', 'Films')}
${row('---', '---', '---', '---', '---', '---')}
${rows.join('\n')}

${clip}
## Everything else

- The outlines of some objects: the annotations of COCO, COCO Consortium,
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- The harbour, the boats seen from above, and the 3D scan: drawn and made by VisioFirm's own scripts.
- VisioFirm's previews of the project types: made from the pictures above, by \`tools/tutorial/previews.py\`.
- The people, the companies and their projects are made up.
`;
}
