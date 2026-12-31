import { inflateRawSync } from 'node:zlib';

/** One file out of a ZIP, or null: walk its local headers, which carry the sizes when the archive is not streamed. */
export function unzip(zip, wanted) {
    for (let at = 0; zip.readUInt32LE(at) === 0x04034b50;) {
        const method = zip.readUInt16LE(at + 8), size = zip.readUInt32LE(at + 18);
        const nameLength = zip.readUInt16LE(at + 26), extra = zip.readUInt16LE(at + 28);
        const name = zip.toString('utf8', at + 30, at + 30 + nameLength);
        const body = zip.subarray(at + 30 + nameLength + extra, at + 30 + nameLength + extra + size);
        if (name === wanted) return (method === 8 ? inflateRawSync(body) : body).toString('utf8');
        at += 30 + nameLength + extra + size;
    }
    return null;
}
