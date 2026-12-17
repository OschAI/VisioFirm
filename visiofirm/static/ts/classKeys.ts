/**
 * What picks each class: its own key (set in Tasks & fields), and the digit
 * of its place in the list, unless another class asked for that digit.
 */
import type { ClassSchema } from './types.js';

export class ClassKeys {
    private readonly byKey = new Map<string, string>();
    private readonly own = new Map<string, string>();

    constructor(classes: readonly string[], schemas: Readonly<Record<string, ClassSchema>> = {}) {
        for (const name of classes) {
            const key = schemas[name]?.hotkey;
            if (!key) continue;
            this.byKey.set(key, name);
            this.own.set(name, key);
        }
        classes.slice(0, 9).forEach((name, index) => {
            const digit = String(index + 1);
            if (this.byKey.has(digit)) return;
            this.byKey.set(digit, name);
            if (!this.own.has(name)) this.own.set(name, digit);
        });
    }

    /** The class a key press picks. */
    classFor(combo: string): string | undefined {
        return this.byKey.get(combo);
    }

    /** The key to show beside a class: its own when it has one. */
    keyFor(name: string): string | undefined {
        return this.own.get(name);
    }
}
