// Checks, brand finishes, export packs, ensemble shots and LoRA training as rows of the top bar's Tasks (plan 5.3).
// A task with no progress figure has percent null (the top bar says Working).
// Started work is announced with: globalThis.dispatchEvent(new Event('freevideo-activity')).
// Read every 3 s while one runs, every 15 s otherwise, and not at all in a hidden tab until it is shown again.
const FAST = 3000, IDLE = 15000;

export function createForkTasks(api) {
    let tasks = [], timer = 0;
    const listeners = new Set();
    const emit = () => { for (const fn of [...listeners]) { try { fn(); } catch { /* A listener must not stop the others. */ } } };
    const rows = () => tasks.map(task => ({
        id: `fork:${task.id}`, source: 'fork', kind: task.kind, view: 'studio',
        cancellable: false, status: 'running', position: 0, text: task.text,
        percent: Number.isFinite(task.fraction) ? task.fraction : null, eta_seconds: Number(task.eta_seconds) || null}));
    async function refresh() {
        clearTimeout(timer); timer = 0;
        const before = JSON.stringify(tasks);
        try {
            const response = await api.fetchApi('/freevideo/activity', {cache: 'no-store'});
            if (response.ok) tasks = (await response.json()).tasks || [];
        } catch { /* Keep what was read; the next read tries again. */ }
        if (JSON.stringify(tasks) !== before) emit();
        if (!document.hidden) timer = setTimeout(refresh, tasks.length ? FAST : IDLE);
    }
    if (typeof document !== 'undefined') {
        document.addEventListener('visibilitychange', () => { if (!document.hidden && !timer) void refresh(); });
        // A dialog that starts work (Report Card, Finish, Export sizes, Ensemble shot) asks for a read straight after.
        globalThis.addEventListener('freevideo-activity', () => void refresh());
    }
    return {rows, refresh, subscribe(fn) { listeners.add(fn); fn(); return () => listeners.delete(fn); }};
}
