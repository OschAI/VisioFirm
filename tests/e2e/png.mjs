import { crc32, deflateSync } from 'node:zlib';

/** One part of a PNG: how long it is, what it is, and a sum to check both by. */
function chunk(type, data) {
    const [length, sum, body] = [Buffer.alloc(4), Buffer.alloc(4), Buffer.concat([Buffer.from(type), data])];
    length.writeUInt32BE(data.length);
    sum.writeUInt32BE(crc32(body));
    return Buffer.concat([length, body, sum]);
}

/** A square PNG of a few colours, different for every seed, so that no two files are equal. */
export function png(seed, size = 64) {
    const header = Buffer.alloc(13);
    header.writeUInt32BE(size, 0);
    header.writeUInt32BE(size, 4);
    header[8] = 8; // bits of a colour
    header[9] = 2; // RGB
    const rows = Buffer.alloc(size * (1 + size * 3));
    for (let y = 0; y < size; y++) {
        for (let x = 0; x < size; x++) rows.set([(seed * 53 + x * 2) & 0xff, (y * 3 + (seed >> 8)) & 0xff, seed & 0xff], y * (1 + size * 3) + 1 + x * 3);
    }
    return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
        chunk('IHDR', header), chunk('IDAT', deflateSync(rows)), chunk('IEND', Buffer.alloc(0))]);
}
