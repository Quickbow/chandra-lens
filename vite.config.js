import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig(function (_a) {
    var command = _a.command, mode = _a.mode;
    var env = loadEnv(mode, '.', '');
    if (command === 'build' && !env.VITE_API_BASE_URL) {
        throw new Error('Set VITE_API_BASE_URL to the deployed backend origin before building.');
    }
    return {
        base: env.GITHUB_PAGES === 'true' ? '/chandra-lens/' : '/',
        plugins: [react()],
    };
});
