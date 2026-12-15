import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'expo-router';
import Constants from 'expo-constants';
import { Platform } from 'react-native';
import {
  ActivityIndicator, ScrollView, StatusBar, StyleSheet, Text, TextInput,
  TouchableOpacity, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import {
  closeMaintenanceSession, getMaintenanceChallenge, getMaintenanceHealth, testMaintenanceProvider, touchMaintenanceSession, verifyMaintenanceChallenge,
  runMaintenanceDiagnostics, getMaintenanceRepairProposals, generateMaintenanceRepairPlan, prepareAutomaticMaintenanceRepair, runAutomaticMaintenanceRepair, previewMaintenanceAIRepair, generateMaintenanceAIRepair, approveMaintenanceRepair, executeMaintenanceRepair, getMaintenanceHistory,
  type MaintenanceRepairProposal, type MaintenanceRepairPlan, type MaintenanceHistoryEvent,
  type AutomaticMaintenancePlan, type MaintenanceDiagnosticReport, type MaintenanceHealthItem, type MaintenanceHealthReport, type MaintenanceInferenceResult,
} from '../maintenanceAuth';

const IDLE_TIMEOUT_MS = 10 * 60 * 1000;

function formatHealthDetail(detail: MaintenanceHealthItem['detail']): string {
  if (typeof detail === 'string') return detail;
  const parts: string[] = [];
  const gb = (bytes: number) => (bytes / (1024 ** 3)).toFixed(2) + ' GB';
  if (typeof detail.used_bytes === 'number') parts.push(gb(detail.used_bytes) + ' used');
  if (typeof detail.total_bytes === 'number') parts.push(gb(detail.total_bytes) + ' total');
  const available = detail.available_bytes ?? detail.free_bytes;
  if (typeof available === 'number') parts.push(gb(available) + (detail.available_bytes !== undefined ? ' available' : ' free'));
  if (typeof detail.used_percent === 'number') parts.push(detail.used_percent.toFixed(1) + '% used');
  return parts.length ? parts.join(' · ') : 'Metrics available.';
}

const sections = [
  { id: 'health', number: '01', title: 'System Health', description: 'Review core service readiness and system status.' },
  { id: 'diagnostics', number: '02', title: 'Diagnostics', description: 'Run read-only checks and understand detected problems.' },
  { id: 'repair', number: '03', title: 'Repair', description: 'Review specific repair proposals before any change.' },
  { id: 'code', number: '04', title: 'Code Modification', description: 'Inspect exact file changes, risks and test requirements.' },
  { id: 'architecture', number: '05', title: 'Architecture Replacement', description: 'Plan high-risk migrations with backup and rollback.' },
  { id: 'backup', number: '06', title: 'Backup & Recovery', description: 'Create, verify and restore protected backups.' },
  { id: 'security', number: '07', title: 'Permissions & Security', description: 'Review access controls and security configuration.' },
  { id: 'history', number: '08', title: 'Maintenance Activity History', description: 'Review proposals, approvals, results and recovery events.' },
] as const;

export default function MaintenanceScreen() {
  const router = useRouter();
  const [challengeId, setChallengeId] = useState('');
  const [challengeNumber, setChallengeNumber] = useState('');
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [sessionToken, setSessionToken] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<string | null>(null);
  const [healthReport, setHealthReport] = useState<MaintenanceHealthReport | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState('');
  const [inferenceResults, setInferenceResults] = useState<Record<string, MaintenanceInferenceResult>>({});
  const [inferenceLoading, setInferenceLoading] = useState<string | null>(null);
  const [diagnosticReport, setDiagnosticReport] = useState<MaintenanceDiagnosticReport | null>(null);
  const [diagnosticLoading, setDiagnosticLoading] = useState(false);
  const [diagnosticError, setDiagnosticError] = useState('');
  const [repairProposals, setRepairProposals] = useState<MaintenanceRepairProposal[]>([]);
  const [selectedProposal, setSelectedProposal] = useState<MaintenanceRepairProposal | null>(null);
  const [repairConfirmation, setRepairConfirmation] = useState('');
  const [repairApprovalToken, setRepairApprovalToken] = useState('');
  const [repairBusy, setRepairBusy] = useState(false);
  const [repairMessage, setRepairMessage] = useState('');
  const [repairPlan, setRepairPlan] = useState<MaintenanceRepairPlan | null>(null);
  const [automaticRepairPlan, setAutomaticRepairPlan] = useState<AutomaticMaintenancePlan | null>(null);
  const [automaticRepairResult, setAutomaticRepairResult] = useState<import('../maintenanceAuth').AutomaticMaintenanceRunResult | null>(null);
  const [repairIssueSummary, setRepairIssueSummary] = useState('');
  const [repairSelectedFiles, setRepairSelectedFiles] = useState('src/maintenance/repair_engine.py');
  const [repairAiPreview, setRepairAiPreview] = useState<import('../maintenanceAuth').MaintenanceAIRepairPreview | null>(null);
  const [repairAiBusy, setRepairAiBusy] = useState(false);
  const [maintenanceHistory, setMaintenanceHistory] = useState<MaintenanceHistoryEvent[]>([]);
  const lastActivity = useRef(0);
  const lastServerTouch = useRef(0);
  const expiring = useRef(false);

  const refreshChallenge = useCallback(async () => {
    setLoading(true);
    try {
      const challenge = await getMaintenanceChallenge();
      setChallengeId(challenge.challengeId);
      setChallengeNumber(challenge.challenge);
      setAnswer('');
      setError('');
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Challenge service is unavailable.');
    } finally {
      setLoading(false);
    }
  }, []);

  const expireSession = useCallback(() => {
    if (expiring.current) return;
    expiring.current = true;
    setSessionToken(null);
    setActiveSection(null);
    setAnswer('');
    setRepairApprovalToken('');
    setSelectedProposal(null);
    setRepairConfirmation('');
    setRepairProposals([]);
    void refreshChallenge().then(() => setError('Workshop access expired after 10 minutes without activity.'));
  }, [refreshChallenge]);

  useEffect(() => {
    const timer = setTimeout(() => { void refreshChallenge(); }, 0);
    return () => clearTimeout(timer);
  }, [refreshChallenge]);

  useEffect(() => {
    if (!sessionToken) return;
    expiring.current = false;
    lastActivity.current = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - lastActivity.current >= IDLE_TIMEOUT_MS) expireSession();
    }, 1000);
    return () => clearInterval(timer);
  }, [sessionToken, expireSession]);

  useEffect(() => {
    if (!sessionToken) return;
    const token = sessionToken;
    return () => { void closeMaintenanceSession(token); };
  }, [sessionToken]);

  function noteActivity() {
    if (!sessionToken) return;
    const now = Date.now();
    if (now - lastActivity.current >= IDLE_TIMEOUT_MS) {
      expireSession();
      return;
    }
    lastActivity.current = now;
    if (now - lastServerTouch.current >= 30_000) {
      lastServerTouch.current = now;
      void touchMaintenanceSession(sessionToken).then(valid => {
        if (valid === false) expireSession();
      });
    }
  }

  async function unlockWorkshop() {
    if (!challengeId || !answer.trim() || loading) return;
    setLoading(true);
    setError('');
    try {
      const session = await verifyMaintenanceChallenge(challengeId, answer.trim());
      setSessionToken(session.accessToken);
      setAnswer('');
      setActiveSection(null);
      lastActivity.current = Date.now();
      lastServerTouch.current = Date.now();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Challenge verification failed.');
    } finally {
      setLoading(false);
    }
  }

  async function runInferenceTest(provider: 'gemini' | 'groq') {
    if (!sessionToken || inferenceLoading) return;
    noteActivity();
    setInferenceLoading(provider);
    setInferenceResults(current => ({
      ...current,
      [provider]: { success: false, provider, status: 'TESTING', detail: 'Sending a fixed test prompt; no chat history or personal data is included.' },
    }));
    try {
      const result = await testMaintenanceProvider(sessionToken, provider);
      setInferenceResults(current => ({ ...current, [provider]: result }));
    } catch (requestError) {
      setInferenceResults(current => ({
        ...current,
        [provider]: {
          success: false, provider, status: 'FAILED',
          detail: requestError instanceof Error ? requestError.message : 'Inference test failed.',
        },
      }));
    } finally {
      setInferenceLoading(null);
    }
  }

  async function runDiagnostics() {
    if (!sessionToken || diagnosticLoading) return;
    noteActivity();
    setDiagnosticLoading(true);
    setDiagnosticError('');
    try {
      const platform = Platform.OS === 'android' || Platform.OS === 'ios' ? Platform.OS : 'web';
      setDiagnosticReport(await runMaintenanceDiagnostics(sessionToken, {
        platform,
        app_version: Constants.expoConfig?.version || 'unknown',
        client_state: 'foreground',
        protocol_version: 1,
      }));
    } catch (requestError) {
      setDiagnosticError(requestError instanceof Error ? requestError.message : 'Diagnostics unavailable.');
    } finally {
      setDiagnosticLoading(false);
    }
  }

  async function refreshRepairProposals() {
    if (!sessionToken || repairBusy) return;
    noteActivity();
    setRepairBusy(true);
    setRepairMessage('');
    setRepairApprovalToken('');
    try {
      setRepairProposals(await getMaintenanceRepairProposals(sessionToken));
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Repair proposals unavailable.');
    } finally {
      setRepairBusy(false);
    }
  }

  async function generateRepairPlan() {
    if (!sessionToken || repairBusy) return;
    noteActivity();
    setRepairBusy(true);
    setRepairMessage('');
    setSelectedProposal(null);
    setRepairApprovalToken('');
    try {
      setRepairPlan(await generateMaintenanceRepairPlan(sessionToken));
      setRepairMessage('Diagnostic repair plan generated. No files were changed and no patches were created.');
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Repair planning failed safely.');
    } finally {
      setRepairBusy(false);
    }
  }

  async function prepareAutomaticRepair() {
    if (!sessionToken || repairAiBusy || repairBusy) return;
    noteActivity();
    setRepairAiBusy(true);
    setRepairMessage('');
    setRepairAiPreview(null);
    try {
      const result = await prepareAutomaticMaintenanceRepair(sessionToken);
      setAutomaticRepairPlan(result.plan);
      if (result.preview_available && result.preview) {
        setRepairAiPreview(result.preview);
        setRepairIssueSummary('Review the automatically identified source validation failures. Propose the smallest safe patch only.');
        setRepairSelectedFiles(result.plan.candidate_files.join('\n'));
        setRepairMessage('Automatic scan complete. Review the exact file list below. No source has been sent to OpenRouter.');
      } else {
        setRepairMessage(result.message);
      }
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Automatic maintenance preparation failed safely.');
    } finally {
      setRepairAiBusy(false);
    }
  }

  async function runSafeAutomaticMaintenance() {
    if (!sessionToken || repairAiBusy || repairBusy) return;
    noteActivity();
    setRepairAiBusy(true);
    setRepairMessage('');
    setAutomaticRepairResult(null);
    try {
      const result = await runAutomaticMaintenanceRepair(sessionToken);
      setAutomaticRepairResult(result);
      setAutomaticRepairPlan(result.repair_plan);
      setRepairMessage(result.message);
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Safe automatic maintenance failed.');
    } finally {
      setRepairAiBusy(false);
    }
  }

  async function previewAIRepair() {
    if (!sessionToken || repairAiBusy || !repairIssueSummary.trim()) return;
    const paths = repairSelectedFiles.split(/[\n,]/).map(value => value.trim()).filter(Boolean);
    setRepairAiBusy(true);
    setRepairAiPreview(null);
    setRepairMessage('');
    try {
      const preview = await previewMaintenanceAIRepair(sessionToken, repairIssueSummary.trim(), paths);
      setRepairAiPreview(preview);
      setRepairMessage('Preview ready. No source files have been sent to OpenRouter yet.');
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Could not prepare the source-sharing preview.');
    } finally {
      setRepairAiBusy(false);
    }
  }

  async function generateAIRepair() {
    if (!sessionToken || !repairAiPreview || repairAiBusy) return;
    setRepairAiBusy(true);
    setRepairMessage('Sending only the reviewed files to OpenRouter after your explicit consent…');
    try {
      const proposal = await generateMaintenanceAIRepair(
        sessionToken, repairAiPreview.preview_id, repairAiPreview.sharing_digest,
      );
      setRepairAiPreview(null);
      setSelectedProposal(proposal);
      setRepairApprovalToken('');
      setRepairConfirmation('');
      setRepairProposals(await getMaintenanceRepairProposals(sessionToken));
      setRepairMessage('OpenRouter generated a proposal. Nothing has been changed. Review the exact patch below.');
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'AI repair generation failed safely.');
    } finally {
      setRepairAiBusy(false);
    }
  }

  async function approveSelectedRepair() {
    if (!sessionToken || !selectedProposal || repairBusy) return;
    setRepairBusy(true);
    setRepairMessage('');
    try {
      const result = await approveMaintenanceRepair(sessionToken, selectedProposal.proposal_id, repairConfirmation || undefined);
      setRepairApprovalToken(result.approval_token);
      setRepairMessage('Approval issued. It expires in ' + result.expires_in_seconds + ' seconds. Execution still requires your separate confirmation.');
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Approval failed.');
    } finally {
      setRepairBusy(false);
    }
  }

  async function executeSelectedRepair() {
    if (!sessionToken || !selectedProposal || !repairApprovalToken || repairBusy) return;
    setRepairBusy(true);
    setRepairMessage('');
    try {
      const result = await executeMaintenanceRepair(sessionToken, selectedProposal.proposal_id, repairApprovalToken);
      setRepairApprovalToken('');
      setRepairMessage('Result: ' + result.status + '. Verified backup: ' + result.backup_id + '.');
      setSelectedProposal(null);
      setRepairConfirmation('');
      setRepairProposals(await getMaintenanceRepairProposals(sessionToken));
    } catch (requestError) {
      setRepairApprovalToken('');
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Execution failed safely.');
    } finally {
      setRepairBusy(false);
    }
  }

  async function refreshMaintenanceHistory() {
    if (!sessionToken || repairBusy) return;
    setRepairBusy(true);
    try {
      setMaintenanceHistory(await getMaintenanceHistory(sessionToken));
    } catch (requestError) {
      setRepairMessage(requestError instanceof Error ? requestError.message : 'Maintenance history unavailable.');
    } finally {
      setRepairBusy(false);
    }
  }

  async function openSection(sectionId: string) {
    noteActivity();
    setActiveSection(sectionId);
    if (!sessionToken) return;
    if (sectionId === 'health') {
      setHealthLoading(true);
      setHealthError('');
      try {
        setHealthReport(await getMaintenanceHealth(sessionToken));
      } catch (requestError) {
        setHealthError(requestError instanceof Error ? requestError.message : 'Health report unavailable.');
      } finally {
        setHealthLoading(false);
      }
    } else if (sectionId === 'diagnostics') {
      await runDiagnostics();
    } else if (sectionId === 'repair') {
      await refreshRepairProposals();
    } else if (sectionId === 'history') {
      await refreshMaintenanceHistory();
    }
  }

  function leaveWorkshop() {
    setRepairApprovalToken('');
    setSelectedProposal(null);
    setRepairConfirmation('');
    setRepairProposals([]);
    setSessionToken(null);
    router.back();
  }

  const selectedSection = sections.find(section => section.id === activeSection);

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar barStyle="light-content" />
      <View style={styles.header}>
        <TouchableOpacity onPress={leaveWorkshop} style={styles.backButton}>
          <Text style={styles.backText}>‹</Text>
        </TouchableOpacity>
        <View style={{ flex: 1 }}>
          <Text style={styles.headerTitle}>SYSTEM MAINTENANCE</Text>
          <Text style={styles.headerSubtitle}>CONTROLLED WORKSHOP</Text>
        </View>
        {sessionToken ? (
          <TouchableOpacity onPress={leaveWorkshop} style={styles.exitButton}>
            <Text style={styles.exitText}>LOCK</Text>
          </TouchableOpacity>
        ) : null}
      </View>

      {!sessionToken ? (
        <View style={styles.center}>
          <View style={styles.panel}>
            <Text style={styles.eyebrow}>OWNER VERIFICATION</Text>
            <Text style={styles.heading}>Enter the workshop</Text>
            <Text style={styles.description}>
              Use the same private offset you already use for Neha. The offset stays on the backend and is never sent to this app.
            </Text>
            {loading && !challengeNumber ? (
              <ActivityIndicator color="#8DDCFF" style={{ marginVertical: 22 }} />
            ) : (
              <View style={styles.challengeBox}>
                <Text style={styles.challengeLabel}>YOUR RANDOM CHALLENGE</Text>
                <Text style={styles.challengeNumber}>{challengeNumber || 'Unavailable'}</Text>
              </View>
            )}
            <TextInput
              value={answer}
              onChangeText={setAnswer}
              keyboardType="number-pad"
              placeholder="Enter calculated answer"
              placeholderTextColor="#7891A5"
              editable={!loading && !!challengeId}
              style={styles.answerInput}
            />
            {!!error && <Text style={styles.error}>{error}</Text>}
            <TouchableOpacity
              onPress={unlockWorkshop}
              disabled={loading || !challengeId || !answer.trim()}
              style={[styles.primaryButton, (loading || !challengeId || !answer.trim()) && styles.disabledButton]}
            >
              {loading ? <ActivityIndicator color="#06111C" /> : <Text style={styles.primaryText}>UNLOCK WORKSHOP</Text>}
            </TouchableOpacity>
            <TouchableOpacity onPress={refreshChallenge} disabled={loading} style={styles.secondaryButton}>
              <Text style={styles.secondaryText}>GENERATE NEW CHALLENGE</Text>
            </TouchableOpacity>
          </View>
        </View>
      ) : (
        <ScrollView contentContainerStyle={styles.content} onTouchStart={noteActivity}>
          <View style={styles.statusPanel}>
            <View style={styles.statusDot} />
            <View style={{ flex: 1 }}>
              <Text style={styles.statusTitle}>WORKSHOP UNLOCKED</Text>
              <Text style={styles.statusDescription}>Session closes after 10 minutes without activity.</Text>
            </View>
            <Text style={styles.sessionTag}>ACTIVE</Text>
          </View>

          {selectedSection ? (
            <View style={styles.sectionPanel}>
              <Text style={styles.eyebrow}>SECTION {selectedSection.number}</Text>
              <Text style={styles.heading}>{selectedSection.title}</Text>
              <Text style={styles.description}>{selectedSection.description}</Text>
              {selectedSection.id === 'health' ? (
                <>
                  <Text style={styles.readOnlyLabel}>READ-ONLY CHECK · NO CHANGES WILL BE MADE</Text>
                  <TouchableOpacity onPress={() => { if (sessionToken) void openSection('health'); }} disabled={healthLoading} style={styles.refreshButton}>
                    <Text style={styles.secondaryText}>{healthLoading ? 'CHECKING…' : 'REFRESH HEALTH CHECKS'}</Text>
                  </TouchableOpacity>
                  {healthLoading ? <ActivityIndicator color="#8DDCFF" style={{ marginVertical: 16 }} /> : null}
                  {!!healthError && <Text style={styles.error}>{healthError}</Text>}
                  {healthReport ? (
                    <>
                      <Text style={styles.reportTimestamp}>Checked {new Date(healthReport.checked_at * 1000).toLocaleString()}</Text>
                      <Text style={styles.healthGroupTitle}>SERVICES</Text>
                      {Object.entries(healthReport.services).map(([key, item]) => (
                        <View key={key} style={styles.healthRow}>
                          <View style={{ flex: 1 }}>
                            <Text style={styles.healthName}>{key.replace(/_/g, ' ').toUpperCase()}</Text>
                            <Text style={styles.healthDetail}>{formatHealthDetail(item.detail)}</Text>
                          </View>
                          <Text style={[styles.healthStatus, item.status === 'ONLINE' ? styles.healthGood : item.status === 'OFFLINE' || item.status === 'AUTH_ERROR' || item.status === 'DEGRADED' ? styles.healthBad : styles.healthNeutral]}>{item.status}</Text>
                        </View>
                      ))}
                      {(['gemini', 'groq'] as const).map(provider => (
                        <View key={provider} style={styles.inferenceTestBox}>
                          <TouchableOpacity
                            onPress={() => { void runInferenceTest(provider); }}
                            disabled={inferenceLoading !== null}
                            style={[styles.inferenceButton, inferenceLoading !== null && styles.disabledButton]}
                          >
                            <Text style={styles.secondaryText}>
                              {inferenceLoading === provider ? 'TESTING ' + provider.toUpperCase() + '…' : 'TEST ' + provider.toUpperCase() + ' RESPONSE'}
                            </Text>
                          </TouchableOpacity>
                          {inferenceResults[provider] ? (
                            <Text style={styles.healthDetail}>
                              {inferenceResults[provider].status}: {inferenceResults[provider].detail}
                            </Text>
                          ) : (
                            <Text style={styles.healthDetail}>Sends one fixed, short test prompt. No conversation history is sent.</Text>
                          )}
                        </View>
                      ))}
                      <Text style={styles.healthGroupTitle}>DEVICE RESOURCES</Text>
                      {Object.entries(healthReport.device).map(([key, item]) => (
                        <View key={key} style={styles.healthRow}>
                          <View style={{ flex: 1 }}>
                            <Text style={styles.healthName}>{key.toUpperCase()}</Text>
                            <Text style={styles.healthDetail}>{formatHealthDetail(item.detail)}</Text>
                          </View>
                          <Text style={[styles.healthStatus, item.status === 'AVAILABLE' ? styles.healthGood : styles.healthNeutral]}>{item.status}</Text>
                        </View>
                      ))}
                    </>
                  ) : null}
                </>
              ) : selectedSection.id === 'diagnostics' ? (
                <>
                  <Text style={styles.readOnlyLabel}>READ-ONLY DIAGNOSTICS · NO REPAIRS OR RESTARTS</Text>
                  <Text style={styles.healthDetail}>Checks component files and service reachability. It does not run model inference, read chat history, or access personal memories.</Text>
                  <TouchableOpacity onPress={() => { void runDiagnostics(); }} disabled={diagnosticLoading} style={styles.refreshButton}>
                    <Text style={styles.secondaryText}>{diagnosticLoading ? 'RUNNING DIAGNOSTICS…' : 'RUN DIAGNOSTICS AGAIN'}</Text>
                  </TouchableOpacity>
                  {diagnosticLoading ? <ActivityIndicator color="#8DDCFF" style={{ marginVertical: 16 }} /> : null}
                  {!!diagnosticError && <Text style={styles.error}>{diagnosticError}</Text>}
                  {diagnosticReport ? (
                    <>
                      <Text style={styles.reportTimestamp}>Completed {new Date(diagnosticReport.completed_at * 1000).toLocaleString()} · {diagnosticReport.duration_ms} ms</Text>
                      <Text style={styles.healthGroupTitle}>OVERALL: {diagnosticReport.overall_status.replace(/_/g, ' ')}</Text>
                      {diagnosticReport.findings.map(item => (
                        <View key={item.id} style={styles.diagnosticCard}>
                          <View style={styles.healthRow}>
                            <View style={{ flex: 1 }}>
                              <Text style={styles.healthName}>{item.category.toUpperCase()} · {item.id.split('.').pop()?.replace(/_/g, ' ')}</Text>
                            </View>
                            <Text style={[styles.healthStatus, item.severity === 'critical' || item.severity === 'high' ? styles.healthBad : item.severity === 'info' ? styles.healthGood : styles.healthNeutral]}>{item.status}</Text>
                          </View>
                          <Text style={styles.healthDetail}>Severity: {String(item.severity ?? 'unknown').toUpperCase()}</Text>
                          <Text style={styles.healthDetail}>Evidence: {item.evidence}</Text>
                          <Text style={styles.healthDetail}>Possible cause: {item.probable_cause}</Text>
                          <Text style={styles.healthDetail}>Next step: {item.next_step}</Text>
                        </View>
                      ))}
                      <Text style={styles.healthDetail}>CLIENT_CONNECTED confirms only that this app reached the authenticated backend. Android accessibility state and actual screen rendering remain unverified.</Text>
                    </>
                  ) : null}
                </>
              ) : selectedSection.id === 'repair' ? (
                <>
                  <Text style={styles.readOnlyLabel}>REVIEW FIRST · NO CHANGE WITHOUT YOUR APPROVAL</Text>
                  <Text style={styles.readOnlyLabel}>DETERMINISTIC PLANNING · NO AI REQUIRED</Text>
                  <Text style={styles.healthDetail}>Generate a bounded plan from fresh diagnostics. This step does not generate code patches, run commands, or change files.</Text>
                  <TouchableOpacity onPress={() => { void generateRepairPlan(); }} disabled={repairBusy} style={styles.refreshButton}>
                    <Text style={styles.secondaryText}>{repairBusy ? 'PLANNING…' : 'GENERATE REPAIR PLAN'}</Text>
                  </TouchableOpacity>
                  {repairPlan ? (
                    <View style={styles.diagnosticCard}>
                      <Text style={styles.healthName}>PLAN SUMMARY</Text>
                      <Text style={styles.healthDetail}>Findings reviewed: {repairPlan.summary.findings_reviewed} · Action items: {repairPlan.summary.action_items} · Manual intervention: {repairPlan.summary.manual_intervention}</Text>
                      {repairPlan.items.length === 0 ? <Text style={styles.healthDetail}>No action items. Current diagnostics did not identify a problem requiring attention.</Text> : null}
                      {repairPlan.items.map(item => (
                        <View key={item.finding_id} style={styles.diagnosticCard}>
                          <Text style={styles.healthName}>{item.category} · {item.status}</Text>
                          <Text style={styles.healthDetail}>{item.instruction}</Text>
                          <Text style={styles.healthDetail}>{item.reason}</Text>
                        </View>
                      ))}
                    </View>
                  ) : null}
                  <Text style={styles.readOnlyLabel}>AUTOMATIC SAFE REPAIR RUNNER</Text>
                  <Text style={styles.healthDetail}>Runs fresh diagnostics and performs only the registered low-risk cleanup: generated Python bytecode caches. It never edits source code, contacts an AI provider, or runs shell commands. Code repairs continue through the separate proposal and approval flow.</Text>
                  <TouchableOpacity onPress={() => { void runSafeAutomaticMaintenance(); }} disabled={repairAiBusy || repairBusy} style={styles.primaryButton}>
                    <Text style={styles.primaryText}>{repairAiBusy ? 'RUNNING SAFE MAINTENANCE…' : 'RUN SAFE AUTOMATIC MAINTENANCE'}</Text>
                  </TouchableOpacity>
                  {automaticRepairResult ? (
                    <View style={styles.diagnosticCard}>
                      <Text style={styles.healthName}>AUTOMATIC RUN: {automaticRepairResult.automatic_result.success ? 'COMPLETED' : 'PARTIAL'}</Text>
                      <Text style={styles.healthDetail}>Generated cache files removed: {automaticRepairResult.automatic_result.summary.files_removed} · Empty cache folders removed: {automaticRepairResult.automatic_result.summary.directories_removed} · Failures: {automaticRepairResult.automatic_result.summary.failures}</Text>
                      <Text style={styles.healthDetail}>Source modified: No · External provider contacted: No · Shell commands: No.</Text>
                      {automaticRepairResult.automatic_result.actions.flatMap(action => action.failed_files).map(path => (
                        <Text key={path} style={styles.error}>Could not remove: {path}</Text>
                      ))}
                    </View>
                  ) : null}
                  <Text style={styles.readOnlyLabel}>AUTOMATIC MAINTENANCE · SAFE SCAN</Text>
                  <Text style={styles.healthDetail}>Scan fresh diagnostics, map known source-validation failures to a fixed safe file allowlist, and prepare a local preview. This does not contact OpenRouter or modify files.</Text>
                  <TouchableOpacity onPress={() => { void prepareAutomaticRepair(); }} disabled={repairAiBusy || repairBusy} style={styles.primaryButton}>
                    <Text style={styles.primaryText}>{repairAiBusy ? 'SCANNING…' : 'AUTOMATICALLY SCAN & PREPARE REPAIR'}</Text>
                  </TouchableOpacity>
                  {automaticRepairPlan ? (
                    <View style={styles.diagnosticCard}>
                      <Text style={styles.healthName}>AUTOMATIC SCAN RESULT</Text>
                      <Text style={styles.healthDetail}>Reviewed: {automaticRepairPlan.summary.findings_reviewed} · Repair candidates: {automaticRepairPlan.summary.repair_candidates} · Manual review: {automaticRepairPlan.summary.manual_review}</Text>
                      {automaticRepairPlan.items.map((item, index) => (
                        <View key={item.finding_id + index} style={styles.healthRow}>
                          <View style={{ flex: 1 }}>
                            <Text style={styles.healthName}>{item.state} · {item.finding_id}</Text>
                            <Text style={styles.healthDetail}>{item.status} · {item.source_path || 'No source file selected'}</Text>
                            <Text style={styles.healthDetail}>{item.next_step}</Text>
                          </View>
                        </View>
                      ))}
                      <Text style={styles.healthDetail}>Provider contacted: No · Source shared: No · Files modified: No.</Text>
                    </View>
                  ) : null}
                  <Text style={styles.readOnlyLabel}>OPENROUTER AI REPAIR · SEPARATE FROM GEMINI/GROQ CHAT</Text>
                  <Text style={styles.healthDetail}>Choose the exact source files and describe one issue. Preview shows filenames, sizes and SHA-256 hashes only. Nothing is sent until you press the separate consent button.</Text>
                  <TextInput
                    value={repairIssueSummary}
                    onChangeText={value => { setRepairIssueSummary(value); setRepairAiPreview(null); }}
                    placeholder="Describe the specific bug to repair"
                    placeholderTextColor="#7891A5"
                    multiline
                    style={[styles.answerInput, { minHeight: 72, textAlignVertical: 'top' }]}
                  />
                  <TextInput
                    value={repairSelectedFiles}
                    onChangeText={value => { setRepairSelectedFiles(value); setRepairAiPreview(null); }}
                    placeholder="Project-relative source paths, comma separated"
                    placeholderTextColor="#7891A5"
                    multiline
                    style={[styles.answerInput, { minHeight: 64, textAlignVertical: 'top' }]}
                  />
                  <TouchableOpacity onPress={() => { void previewAIRepair(); }} disabled={repairAiBusy || !repairIssueSummary.trim()} style={styles.refreshButton}>
                    <Text style={styles.secondaryText}>{repairAiBusy ? 'PREPARING…' : 'PREVIEW EXACT DATA TO SHARE'}</Text>
                  </TouchableOpacity>
                  {repairAiPreview ? (
                    <View style={styles.diagnosticCard}>
                      <Text style={styles.healthName}>EXTERNAL SHARING PREVIEW</Text>
                      <Text style={styles.healthDetail}>Provider: OpenRouter · Model: {repairAiPreview.model}</Text>
                      <Text style={styles.healthDetail}>Issue summary and {repairAiPreview.diagnostic_fact_count} diagnostic facts will also be sent.</Text>
                      {repairAiPreview.files.map(file => (
                        <View key={file.path} style={styles.healthRow}>
                          <View style={{ flex: 1 }}>
                            <Text style={styles.healthName}>{file.path}</Text>
                            <Text style={styles.healthDetail}>{file.bytes} bytes · SHA-256 {file.sha256}</Text>
                          </View>
                        </View>
                      ))}
                      <Text style={styles.healthDetail}>{repairAiPreview.notice}</Text>
                      <Text style={styles.healthDetail}>This consent authorizes sending only the files listed above, their contents, the issue summary and the listed diagnostic facts. It does not approve applying any patch.</Text>
                      <TouchableOpacity onPress={() => { void generateAIRepair(); }} disabled={repairAiBusy} style={[styles.primaryButton, repairAiBusy && styles.disabledButton]}>
                        <Text style={styles.primaryText}>I CONSENT · SEND THESE FILES TO OPENROUTER</Text>
                      </TouchableOpacity>
                    </View>
                  ) : null}
                  <Text style={styles.readOnlyLabel}>PATCH PROPOSALS · REVIEW BEFORE EXECUTION</Text>
                  <Text style={styles.healthDetail}>Neha's repair proposals appear here after the backend prepares and fingerprints an exact patch. Each approval is single-use and expires after 120 seconds.</Text>
                  <TouchableOpacity onPress={() => { void refreshRepairProposals(); }} disabled={repairBusy} style={styles.refreshButton}>
                    <Text style={styles.secondaryText}>{repairBusy ? 'LOADING…' : 'REFRESH REPAIR PROPOSALS'}</Text>
                  </TouchableOpacity>
                  {!!repairMessage && <Text style={styles.healthDetail}>{repairMessage}</Text>}
                  {repairProposals.length === 0 ? <Text style={styles.comingSoon}>No pending repair proposals. Diagnostics are read-only; proposal generation must be initiated by Neha's repair planner.</Text> : null}
                  {repairProposals.map(item => (
                    <TouchableOpacity key={item.proposal_id} onPress={() => { setSelectedProposal(item); setRepairApprovalToken(''); setRepairConfirmation(''); }} style={[styles.diagnosticCard, selectedProposal?.proposal_id === item.proposal_id && { borderColor: '#8DDCFF' }]}>
                      <Text style={styles.healthName}>{item.title}</Text>
                      <Text style={[styles.healthStatus, { color: item.risk_level === 'critical' ? '#FF7777' : item.risk_level === 'high' ? '#FFB36B' : item.risk_level === 'medium' ? '#F0D477' : '#8DDCFF' }]}>{item.risk_label} RISK</Text>
                      <Text style={styles.healthDetail}>{item.affected_files.join('\n')}</Text>
                    </TouchableOpacity>
                  ))}
                  {selectedProposal ? (
                    <View style={styles.diagnosticCard}>
                      <Text style={styles.healthGroupTitle}>PROPOSAL REVIEW</Text>
                      <Text style={styles.healthName}>{selectedProposal.title}</Text>
                      <Text style={styles.healthDetail}>Why: {selectedProposal.why}</Text>
                      <Text style={styles.healthDetail}>How: {selectedProposal.how}</Text>
                      <Text style={styles.healthDetail}>Risk reasons: {selectedProposal.risk_reasons.join(' ')}</Text>
                      <Text style={styles.healthDetail}>Files: {selectedProposal.affected_files.join(', ')}</Text>
                      <Text style={styles.healthGroupTitle}>EXACT PATCH</Text>
                      <Text selectable style={styles.healthDetail}>{selectedProposal.patch}</Text>
                      <Text style={styles.healthGroupTitle}>EXPECTED OUTCOMES</Text>
                      {selectedProposal.critical_outcomes.map((item, index) => <Text key={index} style={styles.healthDetail}>• {item}</Text>)}
                      <Text style={styles.healthGroupTitle}>VERIFICATION</Text>
                      {selectedProposal.verification_steps.map((item, index) => <Text key={index} style={styles.healthDetail}>• {item}</Text>)}
                      <Text style={styles.healthGroupTitle}>RECOVERY PLAN</Text>
                      <Text style={styles.healthDetail}>{selectedProposal.recovery_plan}</Text>
                      <Text style={styles.healthDetail}>{selectedProposal.backup_policy}</Text>
                      {selectedProposal.extra_confirmation ? (
                        <TextInput value={repairConfirmation} onChangeText={setRepairConfirmation} placeholder={selectedProposal.extra_confirmation} placeholderTextColor="#7891A5" autoCapitalize="characters" style={styles.answerInput} />
                      ) : null}
                      {!repairApprovalToken ? (
                        <TouchableOpacity onPress={() => { void approveSelectedRepair(); }} disabled={repairBusy || (!!selectedProposal.extra_confirmation && repairConfirmation !== selectedProposal.extra_confirmation)} style={[styles.primaryButton, repairBusy && styles.disabledButton]}>
                          <Text style={styles.primaryText}>I REVIEWED THIS · APPROVE</Text>
                        </TouchableOpacity>
                      ) : (
                        <TouchableOpacity onPress={() => { void executeSelectedRepair(); }} disabled={repairBusy} style={[styles.primaryButton, repairBusy && styles.disabledButton]}>
                          <Text style={styles.primaryText}>EXECUTE APPROVED REPAIR</Text>
                        </TouchableOpacity>
                      )}
                    </View>
                  ) : null}
                </>
              ) : selectedSection.id === 'history' ? (
                <>
                  <Text style={styles.readOnlyLabel}>OWNER-ONLY MAINTENANCE HISTORY</Text>
                  <TouchableOpacity onPress={() => { void refreshMaintenanceHistory(); }} disabled={repairBusy} style={styles.refreshButton}><Text style={styles.secondaryText}>REFRESH HISTORY</Text></TouchableOpacity>
                  {maintenanceHistory.map((item, index) => (
                    <View key={item.proposal_id + item.timestamp + index} style={styles.diagnosticCard}>
                      <Text style={styles.healthName}>{item.status} · {item.risk_level.toUpperCase()}</Text>
                      <Text style={styles.healthDetail}>{new Date(item.timestamp * 1000).toLocaleString()}</Text>
                      <Text style={styles.healthDetail}>{item.detail}</Text>
                      <Text style={styles.healthDetail}>{item.affected_files.join(', ')}</Text>
                      {!!item.backup_id && <Text style={styles.healthDetail}>Backup: {item.backup_id}</Text>}
                    </View>
                  ))}
                  {maintenanceHistory.length === 0 ? <Text style={styles.healthDetail}>No maintenance events recorded yet.</Text> : null}
                </>
              ) : (
                <Text style={styles.comingSoon}>
                  This section is part of the workshop foundation. Its maintenance functions will be added in later development phases. No system changes can be made from this screen yet.
                </Text>
              )}
              <TouchableOpacity onPress={() => { noteActivity(); setActiveSection(null); }} style={styles.primaryButton}>
                <Text style={styles.primaryText}>BACK TO WORKSHOP</Text>
              </TouchableOpacity>
            </View>
          ) : (
            <>
              <Text style={styles.sectionHeading}>MAINTENANCE SECTIONS</Text>
              <Text style={styles.sectionIntro}>Choose a section. Repair execution requires an exact proposal, verified backup, owner approval and successful post-change verification.</Text>
              {sections.map(section => (
                <TouchableOpacity
                  key={section.id}
                  onPress={() => { void openSection(section.id); }}
                  style={styles.sectionCard}
                >
                  <Text style={styles.sectionNumber}>{section.number}</Text>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.sectionTitle}>{section.title}</Text>
                    <Text style={styles.sectionDescription}>{section.description}</Text>
                  </View>
                  <Text style={styles.chevron}>›</Text>
                </TouchableOpacity>
              ))}
            </>
          )}
        </ScrollView>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#05080D' },
  header: {
    flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16,
    paddingVertical: 12, backgroundColor: '#0B111A',
    borderBottomWidth: 1, borderBottomColor: '#263D50',
  },
  backButton: {
    width: 38, height: 38, borderRadius: 12, marginRight: 11,
    borderWidth: 1, borderColor: '#344E62', alignItems: 'center', justifyContent: 'center',
  },
  backText: { color: '#D9F1FF', fontSize: 28, lineHeight: 31, marginTop: -3 },
  headerTitle: { color: '#EAF6FF', fontSize: 12, fontWeight: '900', letterSpacing: 1.2 },
  headerSubtitle: { color: '#7192A9', fontSize: 9, letterSpacing: 2, marginTop: 4 },
  exitButton: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 10, borderWidth: 1, borderColor: '#6B8294' },
  exitText: { color: '#BBD2E1', fontSize: 10, fontWeight: '900', letterSpacing: 1 },
  center: { flex: 1, justifyContent: 'center', padding: 20 },
  panel: { backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 18, padding: 20 },
  eyebrow: { color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2 },
  heading: { color: '#F0F7FF', fontSize: 23, fontWeight: '900', marginTop: 10 },
  description: { color: '#9BB1C2', fontSize: 13, lineHeight: 20, marginTop: 9 },
  challengeBox: { backgroundColor: '#101F2D', borderWidth: 1, borderColor: '#31546D', borderRadius: 14, padding: 16, alignItems: 'center', marginTop: 20 },
  challengeLabel: { color: '#7FA9C2', fontSize: 9, fontWeight: '800', letterSpacing: 1.5 },
  challengeNumber: { color: '#DFF6FF', fontSize: 34, fontWeight: '900', letterSpacing: 5, marginTop: 8 },
  answerInput: { color: '#FFFFFF', backgroundColor: '#101D2A', borderColor: '#38546A', borderWidth: 1, borderRadius: 11, padding: 13, marginTop: 14, fontSize: 16 },
  error: { color: '#FF9B9B', fontSize: 12, lineHeight: 18, marginTop: 10 },
  primaryButton: { backgroundColor: '#8DDCFF', borderRadius: 11, padding: 14, alignItems: 'center', marginTop: 17 },
  disabledButton: { opacity: 0.45 },
  primaryText: { color: '#06111C', fontSize: 11, fontWeight: '900', letterSpacing: 1 },
  secondaryButton: { padding: 13, alignItems: 'center', marginTop: 5 },
  secondaryText: { color: '#9CCCE5', fontSize: 10, fontWeight: '800', letterSpacing: 1 },
  content: { padding: 16, paddingBottom: 32 },
  statusPanel: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#0C1D1A', borderWidth: 1, borderColor: '#276A58', borderRadius: 14, padding: 14, marginBottom: 22 },
  statusDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: '#59D5A8', marginRight: 11 },
  statusTitle: { color: '#B8F2DC', fontSize: 11, fontWeight: '900', letterSpacing: 1 },
  statusDescription: { color: '#83B5A4', fontSize: 10, marginTop: 4 },
  sessionTag: { color: '#9BE3C9', fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  sectionHeading: { color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2, marginBottom: 7 },
  sectionIntro: { color: '#7893A8', fontSize: 12, lineHeight: 18, marginBottom: 13 },
  sectionCard: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 14, padding: 14, marginBottom: 9 },
  sectionNumber: { color: '#76CFFF', fontSize: 17, fontWeight: '900', width: 35 },
  sectionTitle: { color: '#EAF6FF', fontSize: 12, fontWeight: '800' },
  sectionDescription: { color: '#809AAF', fontSize: 10, lineHeight: 15, marginTop: 4 },
  chevron: { color: '#7CAAC3', fontSize: 24, marginLeft: 9 },
  sectionPanel: { backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 16, padding: 18 },
  comingSoon: { color: '#D6B98A', fontSize: 12, lineHeight: 19, marginTop: 18, backgroundColor: '#211B12', padding: 12, borderRadius: 10 },
  readOnlyLabel: { color: '#82CDB5', fontSize: 9, fontWeight: '900', letterSpacing: 1, marginTop: 18 },
  refreshButton: { alignSelf: 'flex-start', borderWidth: 1, borderColor: '#38546A', borderRadius: 9, paddingHorizontal: 12, paddingVertical: 10, marginTop: 12 },
  reportTimestamp: { color: '#7893A8', fontSize: 9, marginTop: 12 },
  healthGroupTitle: { color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 1.5, marginTop: 18, marginBottom: 7 },
  healthRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#101A26', borderWidth: 1, borderColor: '#243B4E', borderRadius: 10, padding: 11, marginBottom: 7 },
  healthName: { color: '#EAF6FF', fontSize: 10, fontWeight: '800', letterSpacing: 0.5 },
  healthDetail: { color: '#8199AC', fontSize: 10, lineHeight: 15, marginTop: 4, paddingRight: 8 },
  healthStatus: { fontSize: 9, fontWeight: '900', marginLeft: 8 },
  healthGood: { color: '#70D6B0' },
  healthBad: { color: '#FF9999' },
  healthNeutral: { color: '#A9B7C4' },
  inferenceTestBox: { backgroundColor: '#0D1722', borderWidth: 1, borderColor: '#263D50', borderRadius: 10, padding: 11, marginBottom: 8 },
  diagnosticCard: { backgroundColor: '#0D1722', borderWidth: 1, borderColor: '#263D50', borderRadius: 10, padding: 10, marginTop: 8 },
  inferenceButton: { alignSelf: 'flex-start', borderWidth: 1, borderColor: '#38546A', borderRadius: 9, paddingHorizontal: 12, paddingVertical: 10 },
});
