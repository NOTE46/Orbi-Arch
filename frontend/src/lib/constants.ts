export const DEV_ORIGIN = 'http://127.0.0.1:5173';
export const KEY_STORAGE_NOTICE = 'API keys are write-only and saved in your OS Credential Manager when the local backend is running.';
export const DEMO_NOTICE = 'Demo';
export const API_BASE_URL =
  typeof window !== 'undefined' && window.location.port !== '5173' && window.location.origin.startsWith('http')
    ? window.location.origin
    : 'http://127.0.0.1:8000';
