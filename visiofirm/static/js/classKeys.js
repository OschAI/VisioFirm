export class ClassKeys {
    byKey = new Map();
    own = new Map();
    constructor(classes, schemas = {}) {
        for (const name of classes) {
            const key = schemas[name]?.hotkey;
            if (!key)
                continue;
            this.byKey.set(key, name);
            this.own.set(name, key);
        }
        classes.slice(0, 9).forEach((name, index) => {
            const digit = String(index + 1);
            if (this.byKey.has(digit))
                return;
            this.byKey.set(digit, name);
            if (!this.own.has(name))
                this.own.set(name, digit);
        });
    }
    /** The class a key press picks. */
    classFor(combo) {
        return this.byKey.get(combo);
    }
    /** The key to show beside a class: its own when it has one. */
    keyFor(name) {
        return this.own.get(name);
    }
}
//# sourceMappingURL=classKeys.js.map