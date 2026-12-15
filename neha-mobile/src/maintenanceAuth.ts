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
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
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

export async function runMaintenanceDiagnostics(
  accessToken: string,
  client: { platform: 'android' | 'ios' | 'web'; app_version: string; client_state: 'foreground'; protocol_version: 1 },
): Promise<MaintenanceDiagnosticReport> {
  if (!API_URL || !accessToken) throw new Error('A valid maintenance session is required.');
  const response = await fetch(API_URL + '/maintenance/diagnostics/run', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + accessToken, 'Content-Type': 'application/json' },
    body: JSON.stringify(client),
  });
  const data = await response.json();
  if (response.status === 401) throw new Error('Workshop session expired. Unlock the workshop again.');
  if (!response.ok || data.success !== true || data.read_only !== true) {
    throw new Error(data.error || 'Diagnostics could not be completed.');
  }
  return data as MaintenanceDiagnosticReport;
}

export type MaintenanceRepairProposal = {
  proposal_id: string; proposal_digest: string; title: string; why: string; how: string;
  affected_files: string[]; patch: string; risk_level: 'low' | 'medium' | 'high' | 'critical';
  risk_label: string; risk_reasons: string[]; critical_outcomes: string[];
  verification_steps: string[]; recovery_plan: string; approval_required: boolean;
  backup_required: boolean; backup_policy: string; extra_confirmation: string | null;
  execution_enabled: boolean;
};
export type MaintenanceAIRepairPreview = {
  success: true; preview_id: string; sharing_digest: string; expires_in_seconds: number;
  provider: 'openrouter'; model: string;
  files: { path: string; sha256: string; bytes: number }[];
  diagnostic_fact_count: number; notice: string;
};
export type MaintenanceHistoryEvent = {
  timestamp: number; proposal_id: string; proposal_digest: string; risk_level: string;
  status: string; backup_id: string; affected_files: string[]; detail: string;
};
async function maintenanceRequest(accessToken: string, path: string, method = 'GET', body?: Record<string, unknown>) {
  if (!API_URL || !accessToken) throw new Error('A valid maintenance session is required.');
  const response = await fetch(API_URL + path, {
    method,
    headers: { Authorization: 'Bearer ' + accessToken, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json();
  if (response.status === 401) throw new Error('Workshop session expired. Unlock the workshop again.');
  if (!response.ok || data.success !== true) throw new Error(data.error || 'Maintenance request failed.');
  return data;
}
export async function getMaintenanceRepairProposals(accessToken: string): Promise<MaintenanceRepairProposal[]> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/proposals');
  return Array.isArray(data.proposals) ? data.proposals as MaintenanceRepairProposal[] : [];
}
export async function previewMaintenanceAIRepair(
  accessToken: string, issueSummary: string, selectedFiles: string[],
): Promise<MaintenanceAIRepairPreview> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/ai/preview', 'POST', {
    issue_summary: issueSummary, selected_files: selectedFiles, diagnostic_facts: [],
  });
  return data as MaintenanceAIRepairPreview;
}
export async function generateMaintenanceAIRepair(
  accessToken: string, previewId: string, sharingDigest: string,
): Promise<MaintenanceRepairProposal> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/ai/generate', 'POST', {
    preview_id: previewId, sharing_digest: sharingDigest, share_with_provider: true,
  });
  if (!data.proposal || data.provider !== 'openrouter') throw new Error('OpenRouter did not return a valid repair proposal.');
  return data.proposal as MaintenanceRepairProposal;
}
export async function approveMaintenanceRepair(accessToken: string, proposalId: string, confirmation?: string): Promise<{ approval_token: string; expires_in_seconds: number }> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/approve', 'POST', { proposal_id: proposalId, ...(confirmation ? { confirmation } : {}) });
  return { approval_token: String(data.approval_token), expires_in_seconds: Number(data.expires_in_seconds || 120) };
}
export async function executeMaintenanceRepair(accessToken: string, proposalId: string, approvalToken: string): Promise<{ success: boolean; status: string; backup_id: string; backup_verified: boolean; verification: Record<string, unknown> }> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/execute', 'POST', { proposal_id: proposalId, approval_token: approvalToken });
  return data as { success: boolean; status: string; backup_id: string; backup_verified: boolean; verification: Record<string, unknown> };
}
export async function getMaintenanceHistory(accessToken: string): Promise<MaintenanceHistoryEvent[]> {
  const data = await maintenanceRequest(accessToken, '/maintenance/history');
  return Array.isArray(data.events) ? data.events as MaintenanceHistoryEvent[] : [];
}

export type MaintenanceRepairPlanItem = {
  finding_id: string;
  category: string;
  status: string;
  action: string;
  instruction: string;
  repair_proposal_created: false;
  reason: string;
};
export type MaintenanceRepairPlan = {
  success: true;
  planner: 'deterministic';
  read_only: true;
  patches_generated: false;
  automatic_execution: false;
  items: MaintenanceRepairPlanItem[];
  summary: { findings_reviewed: number; action_items: number; repairable: number; manual_intervention: number };
  diagnostics: { overall_status?: string; summary?: Record<string, number>; completed_at?: number };
};
export async function generateMaintenanceRepairPlan(accessToken: string): Promise<MaintenanceRepairPlan> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/plan', 'POST', {});
  if (data.read_only !== true || data.patches_generated !== false || data.automatic_execution !== false) {
    throw new Error('Repair planner returned an unsafe or unsupported response.');
  }
  return data as MaintenanceRepairPlan;
}

export type AutomaticMaintenancePlan = {
  success: true;
  planner: 'automatic_conservative';
  read_only: true;
  provider_contacted: false;
  source_shared: false;
  files_modified: false;
  automatic_execution: false;
  items: { finding_id: string; status: string; state: string; source_path: string | null; next_step: string; automatic_execution: false }[];
  candidate_files: string[];
  summary: { findings_reviewed: number; repair_candidates: number; manual_review: number };
};
export type AutomaticMaintenancePreview = {
  success: true;
  preview_available: boolean;
  plan: AutomaticMaintenancePlan;
  preview?: MaintenanceAIRepairPreview;
  message: string;
};
export async function prepareAutomaticMaintenanceRepair(accessToken: string): Promise<AutomaticMaintenancePreview> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/automatic/preview', 'POST', {});
  if (data.plan?.read_only !== true || data.plan?.source_shared !== false ||
      data.plan?.files_modified !== false || data.plan?.automatic_execution !== false) {
    throw new Error('Automatic maintenance planner returned an unsafe or unsupported response.');
  }
  return data as AutomaticMaintenancePreview;
}

export type AutomaticMaintenanceRunResult = {
  success: boolean;
  diagnostics: { overall_status?: string; summary?: Record<string, number> };
  repair_plan: AutomaticMaintenancePlan;
  automatic_result: {
    success: boolean;
    runner: string;
    summary: { actions_run: number; files_removed: number; directories_removed: number; failures: number };
    actions: {
      id: string; status: string; files_removed: number; directories_removed: number;
      failed_files: string[]; removed_paths: string[]; automatic: boolean; risk: string; reason: string;
    }[];
    source_files_modified: false;
    external_provider_contacted: false;
    shell_commands_executed: false;
  };
  message: string;
};

export async function runAutomaticMaintenanceRepair(accessToken: string): Promise<AutomaticMaintenanceRunResult> {
  const data = await maintenanceRequest(accessToken, '/maintenance/repair/automatic/run', 'POST', {});
  if (data.automatic_result?.source_files_modified !== false ||
      data.automatic_result?.external_provider_contacted !== false ||
      data.automatic_result?.shell_commands_executed !== false) {
    throw new Error('Automatic maintenance runner returned an unsafe or unsupported result.');
  }
  return data as AutomaticMaintenanceRunResult;
}

