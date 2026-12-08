import { defineConfig } from '@playwright/test';

export default defineConfig({
    testDir: '.',
    testMatch: '*.spec.mjs',
    fullyParallel: false,
    workers: 1,
    timeout: 120_000,
    expect: { timeout: 12_000 },
    reporter: process.env.CI ? [['list'], ['github']] : 'list',
    use: {
        browserName: 'chromium',
        baseURL: 'http://127.0.0.1:8188',
        viewport: { width: 1280, height: 800 },
        locale: 'en-US',
        launchOptions: process.env.ECLIPSE_E2E_CHROMIUM ? { executablePath: process.env.ECLIPSE_E2E_CHROMIUM } : {},
        screenshot: 'only-on-failure',
        trace: 'retain-on-failure',
    },
    webServer: {
        command: 'python3.12 server.py',
        url: 'http://127.0.0.1:8188/?freevideo=launch',
        timeout: 600_000,
        reuseExistingServer: false,
        gracefulShutdown: { signal: 'SIGTERM', timeout: 12_000 },
    },
});
