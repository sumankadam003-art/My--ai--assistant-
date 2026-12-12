import API_URL from './apiConfig';

export type MaintenanceChallenge = {
  challengeId: string;
  challenge: string;
  expiresIn: number;
};

export type MaintenanceSession = {
  accessToken: string;
  expiresIn: number;
};

export async function getMaintenanceChallenge(): Promise<MaintenanceChallenge> {
  if (!API_URL) throw new Error('API address is not configured.');
  const response = await fetch(API_URL + '/maintenance/auth/challenge', { method: 'POST' });
  const data = await response.json();
  if (!response.ok || data.success !== true || !data.challenge_id) {
    throw new Error(data.error || 'Could not start the maintenance challenge.');
  }
  return {
    challengeId: String(data.challenge_id),
    challenge: String(data.challenge),
    expiresIn: Number(data.expires_in || 120),
  };
}

export async function verifyMaintenanceChallenge(
  challengeId: string,
  answer: string,
): Promise<MaintenanceSession> {
  if (!API_URL) throw new Error('API address is not configured.');
  const response = await fetch(API_URL + '/maintenance/auth/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ challenge_id: challengeId, answer }),
  });
  const data = await response.json();
  if (!response.ok || data.success !== true || !data.access_token) {
    throw new Error(data.error || 'Challenge verification failed. Generate a fresh challenge if needed.');
  }
  return {
    accessToken: String(data.access_token),
    expiresIn: Number(data.expires_in || 600),
  };
}

export async function touchMaintenanceSession(accessToken: string): Promise<boolean | null> {
  if (!API_URL || !accessToken) return null;
  try {
    const response = await fetch(API_URL + '/maintenance/session', {
      headers: { Authorization: 'Bearer ' + accessToken },
    });
    if (response.status === 401) return false;
    return response.ok ? true : null;
  } catch {
    return null;
  }
}

export async function closeMaintenanceSession(accessToken: string): Promise<void> {
  if (!API_URL || !accessToken) return;
  try {
    await fetch(API_URL + '/maintenance/auth/logout', {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + accessToken },
    });
  } catch {
    // The server also drops this in-memory session when it restarts.
  }
}

export type MaintenanceHealthItem = {
  status: string;
  detail: string | {
    total_bytes?: number;
    used_bytes?: number;
    available_bytes?: number;
    free_bytes?: number;
    used_percent?: number;
  };
};

export type MaintenanceHealthReport = {
  success: true;
  read_only: true;
  checked_at: number;
  services: Record<string, MaintenanceHealthItem>;
  device: Record<string, MaintenanceHealthItem>;
};

export async function getMaintenanceHealth(accessToken: string): Promise<MaintenanceHealthReport> {
  if (!API_URL || !accessToken) throw new Error('A valid maintenance session is required.');
  const response = await fetch(API_URL + '/maintenance/health', {
    headers: { Authorization: 'Bearer ' + accessToken },
  });
  const data = await response.json();
  if (response.status === 401) throw new Error('Workshop session expired. Unlock the workshop again.');
  if (!response.ok || data.success !== true || data.read_only !== true) {
    throw new Error(data.error || 'System health report could not be loaded.');
  }
  return data as MaintenanceHealthReport;
}

export type MaintenanceInferenceResult = {
  success: boolean;
  provider: 'gemini' | 'groq';
  status: string;
  detail: string;
};

export async function testMaintenanceProvider(
  accessToken: string,
  provider: 'gemini' | 'groq',
): Promise<MaintenanceInferenceResult> {
  if (!API_URL || !accessToken) throw new Error('A valid maintenance session is required.');
  const response = await fetch(API_URL + '/maintenance/health/inference', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + accessToken,
    },
    body: JSON.stringify({ provider }),
  });
  const data = await response.json();
  if (response.status === 401) throw new Error('Workshop session expired. Unlock the workshop again.');
  if (!response.ok || data.success !== true) {
    return {
      success: false,
      provider,
      status: String(data.status || 'FAILED'),
      detail: String(data.detail || data.error || 'Inference test failed.'),
    };
  }
  return {
    success: true,
    provider,
    status: String(data.status),
    detail: String(data.detail),
  };
}

export type MaintenanceDiagnosticFinding = {
  id: string;
  category: string;
  status: string;
  evidence: string;
  probable_cause: string;
  next_step: string;
};

export type MaintenanceDiagnosticReport = {
  success: true;
  read_only: true;
  inference_performed: false;
  personal_data_accessed: false;
  started_at: number;
  completed_at: number;
  duration_ms: number;
  overall_status: string;
  summary: Record<string, number>;
  findings: MaintenanceDiagnosticFinding[];
};

export async function runMaintenanceDiagnostics(accessToken: string): Promise<MaintenanceDiagnosticReport> {
  if (!API_URL || !accessToken) throw new Error('A valid maintenance session is required.');
  const response = await fetch(API_URL + '/maintenance/diagnostics/run', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + accessToken },
  });
  const data = await response.json();
  if (response.status === 401) throw new Error('Workshop session expired. Unlock the workshop again.');
  if (!response.ok || data.success !== true || data.read_only !== true) {
    throw new Error(data.error || 'Diagnostics could not be completed.');
  }
  return data as MaintenanceDiagnosticReport;
}
