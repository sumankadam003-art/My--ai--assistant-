const configuredApiUrl = process.env.EXPO_PUBLIC_API_URL?.trim();
const fallbackApiUrl = 'http://127.0.0.1:8765';
const candidateApiUrl = configuredApiUrl || fallbackApiUrl;

function validateApiUrl(value: string): string | null {
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return 'API address must use HTTP or HTTPS.';
    if (!parsed.hostname) return 'API address must include a hostname.';
    if (parsed.username || parsed.password) return 'API address must not contain embedded credentials.';
    return null;
  } catch {
    return 'API address is invalid. Check EXPO_PUBLIC_API_URL.';
  }
}

export const API_CONFIG_ERROR = validateApiUrl(candidateApiUrl);
export const API_URL = (API_CONFIG_ERROR ? fallbackApiUrl : candidateApiUrl).replace(/\/+$/, '');
export const API_URL_SOURCE = configuredApiUrl ? 'EXPO_PUBLIC_API_URL' : 'same-device localhost default';
export default API_URL;
