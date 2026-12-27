import type { DemoManifest, DemoManifestEntry, WebScanMeta, WebScanPayload } from '../types/web';

export type ScanErrorKind = 'static_preview' | 'rate_limit' | 'busy' | 'limit_or_timeout' | 'not_found' | 'bad_request' | 'network';

export class WebApiError extends Error {
  readonly kind: ScanErrorKind;
  readonly status?: number;
  readonly retryAfter?: number;

  constructor(kind: ScanErrorKind, message: string, options?: { status?: number; retryAfter?: number }) {
    super(message);
    this.name = 'WebApiError';
    this.kind = kind;
    this.status = options?.status;
    this.retryAfter = options?.retryAfter;
  }
}

const DEFAULT_FALLBACK_DEMOS: DemoManifestEntry[] = [
  {
    slug: 'orbi-arch',
    name: 'Orbi-Arch',
    repo: 'NOTE46/Orbi-Arch',
    description: 'ORBI-ARCH itself',
    commit_sha: '',
    files_scanned: 0,
    total_code_files: 0,
    truncated: false,
  },
];

const STATIC_NOTICE =
  'Static demo preview — live GitHub scanning requires the backend server or local CLI.';

const HEX40_RE = /^[0-9a-f]{40}$/i;
const GITHUB_NAME_RE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

function parseRetryAfter(res: Response): number {
  const raw = res.headers.get('Retry-After');
  const parsed = raw ? Number.parseInt(raw, 10) : Number.NaN;
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 10;
}

export async function loadDemoManifest(): Promise<DemoManifestEntry[]> {
  try {
    const res = await fetch('./demos/manifest.json');
    if (!res.ok) return DEFAULT_FALLBACK_DEMOS;
    const data = (await res.json()) as DemoManifest;
    return Array.isArray(data?.demos) && data.demos.length > 0 ? data.demos : DEFAULT_FALLBACK_DEMOS;
  } catch {
    return DEFAULT_FALLBACK_DEMOS;
  }
}

export async function loadDemoPayload(slug: string, signal?: AbortSignal): Promise<WebScanPayload> {
  const safeSlug = encodeURIComponent(slug.trim().toLowerCase());
  const res = await fetch(`./demos/${safeSlug}.json`, { signal });
  if (!res.ok) {
    throw new WebApiError('not_found', `Demo '${slug}' is not available in this build.`, { status: res.status });
  }
  const ctype = (res.headers.get('content-type') || '').toLowerCase();
  if (ctype && !ctype.includes('json')) {
    throw new WebApiError('not_found', `Demo '${slug}' returned an unexpected response.`);
  }
  return (await res.json()) as WebScanPayload;
}

export async function scanPublicRepo(
  repoInput: string,
  signal?: AbortSignal
): Promise<{ payload: WebScanPayload; cacheStatus: string }> {
  const clean = repoInput.trim();
  if (!clean) {
    throw new WebApiError('bad_request', 'Enter a GitHub repository (owner/repo or https://github.com/owner/repo).');
  }

  let res: Response;
  try {
    res = await fetch(`./api/scan?repo=${encodeURIComponent(clean)}`, { signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    throw new WebApiError('static_preview', STATIC_NOTICE);
  }

  const ctype = (res.headers.get('content-type') || '').toLowerCase();
  if (res.status === 404 && !ctype.includes('json')) {
    throw new WebApiError('static_preview', STATIC_NOTICE, { status: 404 });
  }

  if (!res.ok) {
    let detail = '';
    if (ctype.includes('json')) {
      try {
        const body = (await res.json()) as { detail?: unknown };
        if (typeof body?.detail === 'string') detail = body.detail;
      } catch {
        // Ignore malformed error body
      }
    }
    if (res.status === 429) {
      throw new WebApiError('rate_limit', detail || 'Rate limit exceeded.', {
        status: 429,
        retryAfter: parseRetryAfter(res),
      });
    }
    if (res.status === 503) {
      throw new WebApiError('busy', detail || 'All scan workers are currently busy.', {
        status: 503,
        retryAfter: parseRetryAfter(res),
      });
    }
    if (res.status === 422 || res.status === 504) {
      throw new WebApiError(
        'limit_or_timeout',
        detail || (res.status === 504 ? 'Repository scan timed out.' : 'Repository exceeded public scan limits.'),
        { status: res.status }
      );
    }
    if (res.status === 400) {
      throw new WebApiError('bad_request', detail || 'Invalid GitHub repository format.', { status: 400 });
    }
    if (res.status === 404) {
      throw new WebApiError('not_found', detail || 'Repository not found or is private.', { status: 404 });
    }
    if (!ctype.includes('json')) {
      throw new WebApiError('static_preview', STATIC_NOTICE, { status: res.status });
    }
    throw new WebApiError('network', detail || `Scan request failed (HTTP ${res.status}).`, { status: res.status });
  }

  if (!ctype.includes('json')) {
    throw new WebApiError('static_preview', STATIC_NOTICE, { status: res.status });
  }

  try {
    const payload = (await res.json()) as WebScanPayload;
    return { payload, cacheStatus: res.headers.get('X-Orbi-Cache') ?? '' };
  } catch {
    throw new WebApiError('static_preview', STATIC_NOTICE, { status: res.status });
  }
}

export function buildGitHubFileUrl(
  scanMeta: WebScanMeta | null | undefined,
  repoName: string | null | undefined,
  filePath: string,
  line?: number
): string | null {
  const sha = scanMeta?.full_commit_sha?.trim() ?? '';
  const slug = repoName?.trim() ?? '';
  if (!HEX40_RE.test(sha) || !GITHUB_NAME_RE.test(slug)) return null;
  const encodedPath = filePath.split('/').map(encodeURIComponent).join('/');
  const anchor = typeof line === 'number' && Number.isInteger(line) && line >= 1 ? `#L${line}` : '';
  return `https://github.com/${slug}/blob/${sha}/${encodedPath}${anchor}`;
}
