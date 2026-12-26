/**
 * Late answers. What a place shows is asked for again and again, and the answers
 * come in any order: only the one for what was asked for last may be shown.
 *
 *     const lists = latest();              // one for each place that loads
 *
 *     const isLatest = lists.begin();      // it is asked for something else
 *     const list = await api.list();
 *     if (!isLatest()) return;             // and again since
 */
export type IsLatest = () => boolean;

export interface Latest {
    /** Something is asked for here: what was before it is late from now on. */
    begin(): IsLatest;
    /** Ask for a detail of what was last asked for, which stays what it is. */
    watch(): IsLatest;
}

export function latest(): Latest {
    let turn = 0;
    const watch = (): IsLatest => {
        const mine = turn;
        return () => mine === turn;
    };
    return {
        begin: () => {
            turn++;
            return watch();
        },
        watch,
    };
}
