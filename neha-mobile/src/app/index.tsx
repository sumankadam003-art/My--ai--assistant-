import React, { useEffect, useRef, useState } from 'react';
import { useRouter } from 'expo-router';
import API_URL, { API_CONFIG_ERROR } from '../apiConfig';
import Constants from 'expo-constants';
import {
  Alert, Linking, View, Text, TextInput, TouchableOpacity, ScrollView,
  StyleSheet, StatusBar, KeyboardAvoidingView, Platform, Modal, ActivityIndicator,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getAccessToken, getChallenge, login, logout } from '../auth';
import * as SMS from 'expo-sms';

type ResearchSource = {
  title?: string | null;
  domain?: string | null;
  url?: string | null;
  published_at?: string | null;
  updated_at?: string | null;
  retrieved_at?: string | null;
  retrieval_status?: string | null;
};

type ResearchCitation = {
  title?: string | null;
  domain?: string | null;
  url?: string | null;
  locator?: string | null;
  quote?: string | null;
};

type ResearchFinding = {
  claim_id?: string | null;
  text: string;
  assessment?: string | null;
  assessment_explanation?: string | null;
  citation_status?: string | null;
  citations?: ResearchCitation[];
};

type ResearchPayload = {
  status?: string;
  mode?: string;
  summary?: string | null;
  generated_at?: string | null;
  sources?: ResearchSource[];
  findings?: ResearchFinding[];
  limitations?: string[];
  unresolved_questions?: string[];
  markdown?: string;
};

type Message = {
  id: string;
  text: string;
  from: 'neha' | 'user';
  researchSources?: ResearchSource[];
  researchStatus?: string;
  researchReport?: ResearchPayload;
};

function isSafeResearchUrl(value: unknown): value is string {
  if (typeof value !== 'string' || value.length > 4096) return false;
  try {
    const parsed = new URL(value);
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:')
      && !!parsed.hostname && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

function isExplicitResearchRequest(value: string): boolean {
  return /^\s*research\s*:/i.test(value)
    || /\b(?:deep research|search the web|web search|browse the web|find sources online|look up online)\b/i.test(value);
}

function researchAssessmentLabel(value?: string | null): string {
  switch (value) {
    case 'multiple_source_support': return 'Multiple-source support';
    case 'single_source_support': return 'Single-source support';
    case 'conflicting_evidence': return 'Conflicting evidence';
    case 'unsupported': return 'No validated support';
    default: return 'Assessment unavailable';
  }
}

const nehaReleaseName = String(Constants.expoConfig?.extra?.nehaReleaseName ?? 'Neha 01');
const nehaAppVersion = Constants.expoConfig?.version ?? 'Unknown';
const nehaPackage = Constants.expoConfig?.android?.package ?? 'Unknown';

export default function HomeScreen() {
  const router = useRouter();
  const [historyReady, setHistoryReady] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    {
      id: 'welcome',
      text: "Hello! I'm Neha. My systems are online. What shall we work on today?",
      from: 'neha',
    },
  ]);
  const [input, setInput] = useState('');
  const [mode, setMode] = useState('ONLINE');
  const [researchInProgress, setResearchInProgress] = useState(false);
  const [backendStatus, setBackendStatus] = useState('CHECKING');
  const [loginVisible, setLoginVisible] = useState(false);
  const [settingsVisible, setSettingsVisible] = useState(false);
  const [challengeId, setChallengeId] = useState('');
  const [challengeNumber, setChallengeNumber] = useState('');
  const [loginAnswer, setLoginAnswer] = useState('');
  const [loginError, setLoginError] = useState('');
  const [pendingMessage, setPendingMessage] = useState('');
  const chatScrollRef = useRef<React.ElementRef<typeof ScrollView>>(null);
  const compactionBusy = useRef(false);

  useEffect(() => {
    let active = true;
    const checkBackend = async () => {
      if (API_CONFIG_ERROR) {
        if (active) setBackendStatus('API CONFIGURATION ERROR');
        return;
      }
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 8000);
      try {
        const response = await fetch(`${API_URL}/health`, { signal: controller.signal });
        const raw = await response.text();
        let data: { ok?: boolean; ready?: boolean } | null = null;
        try { data = JSON.parse(raw); } catch { /* Invalid health payload. */ }
        if (!active) return;
        if (!response.ok || !data?.ok) setBackendStatus(`API ERROR · HTTP ${response.status}`);
        else if (data.ready === true) setBackendStatus('API ONLINE · CHAT ROUTER READY');
        else setBackendStatus('API ONLINE · CHAT ROUTER NOT READY');
      } catch (error) {
        if (active) setBackendStatus(error instanceof Error && error.name === 'AbortError' ? 'API CHECK TIMED OUT' : 'API UNREACHABLE');
      } finally {
        clearTimeout(timeout);
      }
    };
    void checkBackend();
    const timer = setInterval(() => { void checkBackend(); }, 10000);
    return () => { active = false; clearInterval(timer); };
  }, []);


  useEffect(() => {
    let active = true;
    const restoreHistory = async () => {
      try {
        const token = await getAccessToken();
        if (!token || API_CONFIG_ERROR) return;
        const response = await fetch(API_URL + '/chat/history', { headers: { Authorization: 'Bearer ' + token } });
        if (!response.ok) throw new Error('Chat history could not be restored.');
        const data: { history?: Array<{ role?: string; content?: string }> } = await response.json();
        if (!active) return;
        if (Array.isArray(data.history) && data.history.length > 0) {
          const restored: Message[] = data.history
            .filter((item): item is { role: 'user' | 'assistant'; content: string } =>
              (item.role === 'user' || item.role === 'assistant') && typeof item.content === 'string')
            .map((item, index) => ({ id: 'restored-' + index, text: item.content, from: item.role === 'user' ? 'user' : 'neha' }));
          if (restored.length > 0) setMessages(restored);
        }
      } catch {
        // Keep the current session usable if history restoration is unavailable.
      } finally {
        if (active) setHistoryReady(true);
      }
    };
    void restoreHistory();
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!historyReady || messages.length === 0) return;
    const timer = setTimeout(async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const history = messages.slice(-40).map(item => ({ role: item.from === 'user' ? 'user' : 'assistant', content: item.text.slice(0, 4000) }));
        await fetch(API_URL + '/chat/history', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
          body: JSON.stringify({ history }),
        });
      } catch {
        // A later message change retries the save.
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [messages, historyReady]);
  useEffect(() => {
    if (!historyReady || messages.length < 26 || compactionBusy.current) return;
    const batch = messages.filter(item => item.id !== 'welcome').slice(0, 25);
    if (batch.length < 25) return;
    compactionBusy.current = true;
    const compact = async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const response = await fetch(API_URL + '/chat/compact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
          body: JSON.stringify({ messages: batch.map(item => ({
            role: item.from === 'user' ? 'user' : 'assistant', content: item.text,
          })) }),
        });
        const data = await response.json();
        if (!response.ok || data.success !== true) return;
        setMessages([{
          id: 'welcome',
          text: "I've reviewed our recent conversation and saved any useful long-term memories. Let's continue.",
          from: 'neha',
        }]);
      } catch {
        // Keep the conversation intact; a later message change retries compaction.
      } finally {
        compactionBusy.current = false;
      }
    };
    void compact();
  }, [messages, historyReady]);

  async function clearAllChat() {
    Alert.alert(
      'Reset all chat?',
      'This permanently clears the active conversation from this device and saved chat history. Saved long-term memories will not be deleted.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Reset chat',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              try {
                const token = await getAccessToken();
                if (!token) throw new Error('Sign in again before resetting chat.');
                const response = await fetch(API_URL + '/chat/history', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
                  body: JSON.stringify({ history: [] }),
                });
                if (!response.ok) throw new Error('The server could not clear saved chat history.');
                setMessages([{
                  id: 'welcome',
                  text: "Hello! I'm Neha. My systems are online. What shall we work on today?",
                  from: 'neha',
                }]);
                setInput('');
                Alert.alert('Chat reset', 'Chat history cleared. Saved long-term memories are unchanged.');
              } catch (error) {
                Alert.alert('Reset failed', error instanceof Error ? error.message : 'Chat history was not cleared.');
              }
            })();
          },
        },
      ],
    );
  }

  async function reportExecutionFeedback(token: string, taskId: string, outcome: 'opened' | 'submitted' | 'cancelled' | 'failed' | 'uncertain') {
    try {
      await fetch(`${API_URL}/execution/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ task_id: taskId, outcome }),
      });
    } catch {
      // The journal will retain the last known state; it must not trigger a retry.
    }
  }

  async function approveChatPlan(planId: string) {
    const token = await getAccessToken();
    if (!token) {
      setMessages(old => [...old, { id: String(Date.now()) + '-approval-login', text: 'Your owner session is missing. Sign in again before approving this plan.', from: 'neha' }]);
      return;
    }
    setMode('EXECUTING');
    try {
      const response = await fetch(`${API_URL}/chat/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ plan_id: planId, owner_confirmed: true }),
      });
      const data = await response.json();
      if (response.status === 401) {
        await logout();
        throw new Error('Your owner session expired. Sign in again.');
      }
      if (!response.ok) throw new Error(data.error || 'The approved plan could not be completed.');
      const actionResults: Array<{ task_id?: string; status?: string; action?: string; launch_url?: string }> = Array.isArray(data.action_results) ? data.action_results : [];
      if (data.sms_payload && typeof data.sms_payload.recipient === 'string' && typeof data.sms_payload.message === 'string') {
        const available = await SMS.isAvailableAsync();
        if (!available) throw new Error('No SMS app is available on this device.');
        const smsResult = await SMS.sendSMSAsync([data.sms_payload.recipient], data.sms_payload.message);
        const smsTask = actionResults.find(item => item.action === 'send_sms' && typeof item.task_id === 'string');
        if (smsTask?.task_id) {
          await reportExecutionFeedback(token, smsTask.task_id, smsResult.result === 'cancelled' ? 'cancelled' : 'submitted');
        }
        const smsNotice = smsResult.result === 'cancelled'
          ? 'SMS composer was cancelled. No message was sent from this flow.'
          : 'Android reported the SMS handoff as submitted. Neha cannot verify delivery.';
        setMessages(old => [...old, { id: String(Date.now()) + '-sms-result', text: smsNotice, from: 'neha' }]);
      }
      if (Array.isArray(data.launch_urls)) {
        for (const url of data.launch_urls) {
          if (typeof url !== 'string') continue;
          try {
            await Linking.openURL(url);
            const task = actionResults.find(item => item.launch_url === url && typeof item.task_id === 'string');
            if (task?.task_id) await reportExecutionFeedback(token, task.task_id, 'opened');
          } catch {
            const task = actionResults.find(item => item.launch_url === url && typeof item.task_id === 'string');
            if (task?.task_id) await reportExecutionFeedback(token, task.task_id, 'failed');
            setMessages(old => [...old, { id: String(Date.now()) + '-launch-error', text: 'Android could not open the requested app link. The action remains incomplete.', from: 'neha' }]);
          }
        }
      }
      setMessages(old => [...old, { id: String(Date.now()) + '-plan-result', text: String(data.reply || 'Action plan finished.'), from: 'neha' }]);
      setMode('ONLINE');
    } catch (error) {
      setMessages(old => [...old, { id: String(Date.now()) + '-plan-error', text: error instanceof Error ? error.message : 'Action plan failed.', from: 'neha' }]);
      setMode('ONLINE');
    }
  }

  async function cancelChatPlan(planId: string) {
    const token = await getAccessToken();
    if (!token) return;
    try {
      await fetch(`${API_URL}/chat/cancel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ plan_id: planId }),
      });
    } catch {
      // The server-side plan also expires automatically.
    }
  }

  async function sendMessage(override?: string) {
    const value = (override ?? input).trim();
    if (!value) return;
    const token = await getAccessToken();
    if (!token) {
      try {
        const challenge = await getChallenge();
        setChallengeId(challenge.challengeId);
        setChallengeNumber(challenge.challenge);
        setPendingMessage(value);
        setLoginAnswer('');
        setLoginError('');
        setLoginVisible(true);
      } catch (error) {
        setLoginError(error instanceof Error ? error.message : 'Login unavailable.');
        setLoginVisible(true);
      }
      return;
    }
    setMessages(old => [...old, { id: String(Date.now()), text: value, from: 'user' }]);
    setInput('');
    const researchRequest = isExplicitResearchRequest(value);
    setResearchInProgress(researchRequest);
    setMode(researchRequest ? 'RESEARCHING' : 'THINKING');
    try {
      if (API_CONFIG_ERROR) throw new Error(API_CONFIG_ERROR);
      const history = messages.slice(-40).map(item => ({
        role: item.from === 'user' ? 'user' : 'assistant',
        content: item.text,
      }));
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 50000);
      let response: Response;
      let rawBody: string;
      try {
        response = await fetch(`${API_URL}/chat`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({ message: value, history }),
          signal: controller.signal,
        });
        rawBody = await response.text();
      } catch (error) {
        if (error instanceof Error && error.name === 'AbortError') throw new Error('Neha API request timed out after 50 seconds. Check that the Termux backend is running.');
        throw new Error(`Cannot reach Neha API at ${API_URL}. Check the Termux server and API address. ${error instanceof Error ? error.message : String(error)}`);
      } finally {
        clearTimeout(timeout);
      }
      let data: {
        reply?: unknown;
        error?: unknown;
        tool_results?: Array<{ reply?: unknown }>;
        pending_plan?: { plan_id?: string; steps?: Array<{ action?: string; arguments?: Record<string, string> }> };
        launch_url?: unknown;
        research?: ResearchPayload;
      } = {};
      try { data = JSON.parse(rawBody); }
      catch { throw new Error(`Neha API returned an invalid response (HTTP ${response.status}).`); }
      if (response.status === 401) {
        await logout();
        const challenge = await getChallenge();
        setChallengeId(challenge.challengeId);
        setChallengeNumber(challenge.challenge);
        setPendingMessage(value);
        setLoginVisible(true);
        setLoginError('Your session expired. Sign in again.');
        return;
      }
      if (!response.ok) throw new Error(typeof data.error === 'string' ? `Neha API error (HTTP ${response.status}): ${data.error}` : `Neha API error (HTTP ${response.status}).`);
      const interpretedToolReply = Array.isArray(data.tool_results)
        ? data.tool_results.map(item => typeof item.reply === 'string' ? item.reply : '').filter(Boolean).join('\n')
        : '';
      const finalReply = typeof data.reply === 'string' && data.reply.trim()
        ? data.reply
        : interpretedToolReply;
      if (!finalReply) throw new Error('Neha API responded, but no user-facing result was available.');
      const researchSources = Array.isArray(data.research?.sources)
        ? data.research.sources.filter(source => !!source && isSafeResearchUrl(source.url))
        : [];
      const researchFindings = Array.isArray(data.research?.findings)
        ? data.research.findings.filter(finding => !!finding && typeof finding.text === 'string')
          .map(finding => ({
            ...finding,
            citations: Array.isArray(finding.citations)
              ? finding.citations.filter(citation => !!citation && (
                  typeof citation.title === 'string' || typeof citation.url === 'string'
                ))
              : [],
          }))
        : [];
      const researchReport = data.research
        ? { ...data.research, sources: researchSources, findings: researchFindings }
        : undefined;
      setMessages(old => [...old, {
        id: String(Date.now()) + '-reply',
        text: finalReply,
        from: 'neha',
        researchSources,
        researchStatus: typeof data.research?.status === 'string' ? data.research.status : undefined,
        researchReport,
      }]);
      if (data.pending_plan && typeof data.pending_plan.plan_id === 'string' && Array.isArray(data.pending_plan.steps)) {
        const planId = data.pending_plan.plan_id;
        const details = data.pending_plan.steps.map((step, index) =>
          `${index + 1}. ${String(step.action || 'Unknown action')}\n${JSON.stringify(step.arguments || {})}`
        ).join('\n\n');
        Alert.alert(
          'Review action plan',
          `Neha proposes these actions:\n\n${details}\n\nYour signed-in owner session and explicit approval are required. Actions run in order; if a later step fails, earlier steps may already have happened.`,
          [
            { text: 'Cancel', style: 'cancel', onPress: () => { void cancelChatPlan(planId); } },
            { text: 'Approve plan', style: 'default', onPress: () => { void approveChatPlan(planId); } },
          ],
          { cancelable: false },
        );
      }
      if (typeof data.launch_url === 'string') {
        try {
          await Linking.openURL(data.launch_url);
        } catch {
          setMessages(old => [...old, { id: String(Date.now()) + '-launch-error', text: 'The action was approved, but Android could not open the requested app link.', from: 'neha' }]);
        }
      }
      setMode('ONLINE');
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unexpected chat request failure.';
      setMessages(old => [...old, { id: String(Date.now()) + '-error', text: detail, from: 'neha' }]);
      setMode('CHAT ERROR');
    } finally {
      setResearchInProgress(false);
    }
  }

  async function submitLogin() {
    try {
      await login(challengeId, loginAnswer);
      const token = await getAccessToken();
      if (token && !API_CONFIG_ERROR) {
        try {
          const response = await fetch(API_URL + '/chat/history', {
            headers: { Authorization: 'Bearer ' + token },
          });
          if (response.ok) {
            const data: { history?: Array<{ role?: string; content?: string }> } = await response.json();
            if (Array.isArray(data.history)) {
              const restored: Message[] = data.history
                .filter((item): item is { role: 'user' | 'assistant'; content: string } =>
                  (item.role === 'user' || item.role === 'assistant') && typeof item.content === 'string')
                .map((item, index) => ({ id: 'restored-' + index, text: item.content, from: item.role === 'user' ? 'user' : 'neha' }));
              if (restored.length > 0) setMessages(restored);
            }
          }
        } catch {
          // Login remains valid even if history cannot be restored.
        }
      }
      setHistoryReady(true);
      setLoginVisible(false);
      setLoginError('');
      setInput(pendingMessage);
      setPendingMessage('');
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : 'Login failed.');
    }
  }

  function notice(title: string, detail: string) {
    setMode(title.toUpperCase());
    setMessages(old => [
      ...old,
      { id: `${Date.now()}-${Math.random()}`, text: detail, from: 'neha' },
    ]);
  }

  return (
    <SafeAreaView style={s.safe}>
      <StatusBar barStyle="light-content" />
      <KeyboardAvoidingView
        style={s.root}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        keyboardVerticalOffset={0}
      >
        <View style={s.header}>
          <View style={s.avatarSmall}>
            <Text style={s.avatarLetter}>N</Text>
            <View style={s.onlineDot} />
          </View>
          <View style={s.identity}>
            <Text style={s.name}>NEHA</Text>
            <Text style={s.status}>{mode}  •  CYBERNETIC CORE</Text>
          </View>
          <TouchableOpacity
            style={[s.headerBtn, { width: 64, marginRight: 8 }]}
            onPress={clearAllChat}
          >
            <Text style={[s.headerBtnText, { fontSize: 10, letterSpacing: 0.5 }]}>RESET</Text>
          </TouchableOpacity>
          <TouchableOpacity
            style={s.headerBtn}
            onPress={() => setSettingsVisible(true)}
          >
            <Text style={s.headerBtnText}>⚙</Text>
          </TouchableOpacity>
        </View>

        <ScrollView
          ref={chatScrollRef}
          style={s.scroll}
          contentContainerStyle={s.content}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
          onContentSizeChange={() => {
            chatScrollRef.current?.scrollToEnd({ animated: true });
          }}
        >
          <View style={s.hero}>
            <View style={s.outerRing}>
              <View style={s.innerRing}>
                <View style={s.face}>
                  <Text style={s.hair}>⌁</Text>
                  <Text style={s.faceEyes}>◉  ◉</Text>
                  <Text style={s.faceNose}>╱</Text>
                  <Text style={s.faceMouth}>﹀</Text>
                </View>
              </View>
              <View style={s.ringDotTop} />
              <View style={s.ringDotBottom} />
            </View>
            <Text style={s.heroName}>NEHA <Text style={s.heroAccent}>AI</Text></Text>
            <Text style={s.heroSubtitle}>YOUR PERSONAL INTELLIGENCE</Text>
            <View style={s.coreBadge}>
              <View style={s.blueDot} />
              <Text style={s.coreText}>CYBERNETIC CORE • READY</Text>
            </View>
          </View>

          <View style={s.voicePanel}>
            <View style={s.panelHeading}>
              <Text style={s.panelTitle}>VOICE INTERFACE</Text>
              <Text style={s.panelTag}>STANDBY</Text>
            </View>
            <View style={s.wave}>
              {Array.from({ length: 31 }).map((_, i) => (
                <View key={i} style={[s.waveBar, { height: 5 + ((i * 13 + 7) % 28) }]} />
              ))}
            </View>
            <TouchableOpacity
              style={s.micOuter}
              onPress={() => notice('Voice demo', 'Microphone integration is not connected yet.')}
            >
              <View style={s.micInner}>
                <Text style={s.micIcon}>🎙</Text>
              </View>
            </TouchableOpacity>
            <Text style={s.voiceHint}>TAP TO ACTIVATE VOICE UI</Text>
          </View>

          <Text style={s.section}>SYSTEM MODULES</Text>
          <View style={s.grid}>
            {[
              ['⚙', 'SYSTEM MAINTENANCE', 'Maintenance workshop'],
              ['⌘', 'OPENCODE', 'AI coding workspace'],
              ['⌕', 'SEARCH', 'Web research'],
              ['▤', 'MEMORY', 'Past context'],
              ['◷', 'PLANNER', 'Daily routine'],
              ['▦', 'TOOLS', 'Quick actions'],
            ].map(([icon, title, sub]) => (
              <TouchableOpacity
                key={title}
                style={s.module}
                onPress={() => {
                  if (title === 'SYSTEM MAINTENANCE') {
                    router.push('/maintenance');
                    return;
                  }
                  if (title === 'OPENCODE') {
                    router.push('/opencode');
                    return;
                  }
                  if (title === 'SEARCH') {
                    setInput(current => current.trim() ? current : 'Research: ');
                    setMode('RESEARCH');
                    return;
                  }
                  notice(title, `${title} module is a UI placeholder. Integration comes next.`);
                }}
              >
                <Text style={s.moduleIcon}>{icon}</Text>
                <Text style={s.moduleTitle}>{title}</Text>
                <Text style={s.moduleSub}>{sub}</Text>
              </TouchableOpacity>
            ))}
          </View>

          <Text style={s.section}>COMMUNICATION LOG</Text>
          {messages.map(m => (
            <View key={m.id} style={[s.messageRow, m.from === 'user' && s.userRow]}>
              {m.from === 'neha' && (
                <View style={s.messageBadge}><Text style={s.badgeText}>N</Text></View>
              )}
              <View style={[s.bubble, m.from === 'user' ? s.userBubble : s.nehaBubble]}>
                {m.from === 'neha' && <Text style={s.sender}>NEHA • AI</Text>}
                <Text style={s.message}>{m.text}</Text>
                {m.researchSources && m.researchSources.length > 0 && (
                  <View style={{ marginTop: 10, borderTopWidth: 1, borderTopColor: '#31516A', paddingTop: 8 }}>
                    <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', letterSpacing: 1, marginBottom: 6 }}>
                      SOURCES {m.researchStatus ? '· ' + m.researchStatus.toUpperCase() : ''}
                    </Text>
                    {m.researchSources.map((source, index) => (
                      <TouchableOpacity
                        key={(source.url || 'source') + '-' + index}
                        style={{ paddingVertical: 6 }}
                        onPress={() => {
                          if (typeof source.url === 'string' && /^https?:\/\//i.test(source.url)) {
                            void Linking.openURL(source.url).catch(() => Alert.alert('Link unavailable', 'Android could not open this source link.'));
                          }
                        }}
                      >
                        <Text style={{ color: '#BDEBFF', fontSize: 12, fontWeight: '700' }}>
                          {index + 1}. {source.title || source.domain || 'Open source'}
                        </Text>
                        <Text style={{ color: '#7F9AAF', fontSize: 10, marginTop: 2 }}>
                          {source.domain || 'Public source'} · {source.published_at || source.updated_at || 'Date not provided'} · {source.retrieval_status || 'unknown'}
                        </Text>
                      </TouchableOpacity>
                    ))}
                  </View>
                )}
                {m.researchReport && (
                  <View style={{ marginTop: 12, borderTopWidth: 1, borderTopColor: '#31516A', paddingTop: 10 }}>
                    <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', letterSpacing: 1, marginBottom: 7 }}>
                      RESEARCH REPORT
                    </Text>
                    {!!m.researchReport.summary && (
                      <View style={{ marginBottom: 10 }}>
                        <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', marginBottom: 4 }}>SUMMARY</Text>
                        <Text style={{ color: '#E2EDF6', fontSize: 12, lineHeight: 18 }}>{m.researchReport.summary}</Text>
                      </View>
                    )}
                    <Text style={{ color: '#7F9AAF', fontSize: 10, marginBottom: 9 }}>
                      {(m.researchReport.mode || 'research').replace(/_/g, ' ').toUpperCase()}
                      {m.researchReport.generated_at ? ' · ' + m.researchReport.generated_at : ''}
                    </Text>
                    {!!m.researchReport.findings?.length && (
                      <View style={{ marginBottom: 10 }}>
                        <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', marginBottom: 6 }}>FINDINGS</Text>
                        {(m.researchReport.findings || []).map((finding, index) => (
                          <View key={finding.claim_id || 'finding-' + index} style={{ marginBottom: 10 }}>
                            <Text style={{ color: '#EDF6FF', fontSize: 12, fontWeight: '700', lineHeight: 18 }}>
                              {index + 1}. {finding.text}
                            </Text>
                            <Text style={{ color: '#9AB4C7', fontSize: 10, marginTop: 3 }}>
                              {researchAssessmentLabel(finding.assessment)}
                              {finding.citation_status ? ' · ' + finding.citation_status.replace(/_/g, ' ') : ''}
                            </Text>
                            {!!finding.assessment_explanation && (
                              <Text style={{ color: '#9AB4C7', fontSize: 10, lineHeight: 15, marginTop: 3 }}>
                                {finding.assessment_explanation}
                              </Text>
                            )}
                            {(finding.citations || []).map((citation, citationIndex) => (
                              <View key={(citation.url || citation.title || 'citation') + '-' + citationIndex}
                                style={{ marginTop: 5, paddingLeft: 8, borderLeftWidth: 2, borderLeftColor: '#416D89' }}>
                                {isSafeResearchUrl(citation.url) ? (
                                  <TouchableOpacity onPress={() => {
                                    void Linking.openURL(citation.url!).catch(() =>
                                      Alert.alert('Link unavailable', 'Android could not open this citation.'));
                                  }}>
                                    <Text style={{ color: '#BDEBFF', fontSize: 11, fontWeight: '700' }}>
                                      {citation.title || citation.domain || 'Open cited source'}
                                    </Text>
                                  </TouchableOpacity>
                                ) : (
                                  <Text style={{ color: '#BDEBFF', fontSize: 11, fontWeight: '700' }}>
                                    {citation.title || citation.domain || 'Source citation'}
                                  </Text>
                                )}
                                {!!citation.locator && (
                                  <Text style={{ color: '#7F9AAF', fontSize: 9 }}>{citation.locator}</Text>
                                )}
                                {!!citation.quote && (
                                  <Text style={{ color: '#AFC1CF', fontSize: 10, lineHeight: 15, marginTop: 2 }}>
                                    “{citation.quote.slice(0, 320)}{citation.quote.length > 320 ? '…' : ''}”
                                  </Text>
                                )}
                              </View>
                            ))}
                          </View>
                        ))}
                      </View>
                    )}
                    {!!m.researchReport.unresolved_questions?.length && (
                      <View style={{ marginBottom: 8 }}>
                        <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', marginBottom: 4 }}>UNRESOLVED QUESTIONS</Text>
                        {(m.researchReport.unresolved_questions || []).map((item, index) => (
                          <Text key={'unresolved-' + index} style={{ color: '#C1CFDA', fontSize: 10, lineHeight: 15, marginBottom: 3 }}>
                            • {item}
                          </Text>
                        ))}
                      </View>
                    )}
                    {!!m.researchReport.limitations?.length && (
                      <View>
                        <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', marginBottom: 4 }}>LIMITATIONS</Text>
                        {(m.researchReport.limitations || []).map((item, index) => (
                          <Text key={'limitation-' + index} style={{ color: '#C1CFDA', fontSize: 10, lineHeight: 15, marginBottom: 3 }}>
                            • {item}
                          </Text>
                        ))}
                      </View>
                    )}
                  </View>
                )}
              </View>
            </View>
          ))}
          {researchInProgress && (
            <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start',
              backgroundColor: '#101D2A', borderWidth: 1, borderColor: '#2E5067',
              borderRadius: 14, padding: 12, marginBottom: 12, maxWidth: '90%' }}>
              <ActivityIndicator size="small" color="#8DDAFF" />
              <View style={{ marginLeft: 10, flex: 1 }}>
                <Text style={{ color: '#8DDAFF', fontSize: 10, fontWeight: '800', letterSpacing: 1 }}>
                  RESEARCH IN PROGRESS
                </Text>
                <Text style={{ color: '#C1CFDA', fontSize: 11, lineHeight: 16, marginTop: 3 }}>
                  Neha is checking accessible public sources. Findings and citations will appear when this request finishes.
                </Text>
              </View>
            </View>
          )}
          <Text style={s.disclaimer}>
            {backendStatus}
          </Text>
        </ScrollView>

        <View style={s.composer}>
          <TextInput
            style={s.input}
            value={input}
            onChangeText={setInput}
            placeholder="Transmit a message..."
            placeholderTextColor="#7F91A5"
            multiline
            maxLength={2000}
          />
          <TouchableOpacity style={s.send} onPress={() => void sendMessage()}>
            <Text style={s.sendText}>➤</Text>
          </TouchableOpacity>
        </View>

        <Modal visible={settingsVisible} animationType="slide" onRequestClose={() => setSettingsVisible(false)}>
          <SafeAreaView style={{ flex: 1, backgroundColor: '#05080D' }}>
            <StatusBar barStyle="light-content" />
            <ScrollView contentContainerStyle={{ padding: 20, paddingBottom: 40 }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 24 }}>
                <TouchableOpacity onPress={() => setSettingsVisible(false)} style={{ width: 42, height: 42, borderRadius: 13, borderWidth: 1, borderColor: '#38546A', alignItems: 'center', justifyContent: 'center', marginRight: 14 }}>
                  <Text style={{ color: '#C6E9FF', fontSize: 25 }}>‹</Text>
                </TouchableOpacity>
                <View>
                  <Text style={{ color: '#79CFFF', fontSize: 9, letterSpacing: 2, fontWeight: '800' }}>SYSTEM CONTROL</Text>
                  <Text style={{ color: '#F0F7FF', fontSize: 19, fontWeight: '900', letterSpacing: 1.5, marginTop: 4 }}>NEHA SETTINGS</Text>
                </View>
              </View>
              <View style={{ alignItems: 'center', padding: 24, borderRadius: 20, borderWidth: 1, borderColor: '#31546D', backgroundColor: '#0B131E', marginBottom: 24 }}>
                <View style={{ width: 64, height: 64, borderRadius: 32, borderWidth: 1.5, borderColor: '#8DDCFF', backgroundColor: '#152C40', alignItems: 'center', justifyContent: 'center' }}>
                  <Text style={{ color: '#D9F5FF', fontSize: 31, fontWeight: '900' }}>N</Text>
                </View>
                <Text style={{ color: '#F1F7FF', fontSize: 24, fontWeight: '900', letterSpacing: 2, marginTop: 14 }}>{nehaReleaseName}</Text>
                <Text style={{ color: '#82B5D1', fontSize: 9, letterSpacing: 1.5, marginTop: 7 }}>PERSONAL INTELLIGENCE SYSTEM</Text>
              </View>
              <Text style={{ color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2, marginBottom: 10 }}>NEHA INFORMATION</Text>
              <View style={{ backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 16, padding: 16, marginBottom: 22 }}>
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 10 }}>
                  <Text style={{ color: '#7F9AAF', fontSize: 12 }}>Release identity</Text>
                  <Text style={{ color: '#EAF6FF', fontSize: 12, fontWeight: '800' }}>{nehaReleaseName}</Text>
                </View>
                <View style={{ height: 1, backgroundColor: '#24394B' }} />
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 10 }}>
                  <Text style={{ color: '#7F9AAF', fontSize: 12 }}>App version</Text>
                  <Text style={{ color: '#EAF6FF', fontSize: 12, fontWeight: '800' }}>{nehaAppVersion}</Text>
                </View>
                <View style={{ height: 1, backgroundColor: '#24394B' }} />
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 10 }}>
                  <Text style={{ color: '#7F9AAF', fontSize: 12 }}>Android package</Text>
                  <Text style={{ color: '#EAF6FF', fontSize: 11, fontWeight: '800', flexShrink: 1, textAlign: 'right' }}>{nehaPackage}</Text>
                </View>
              </View>
              <Text style={{ color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2, marginBottom: 10 }}>SYSTEM PAGES</Text>
              <View style={{ backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 16, padding: 12, marginBottom: 22 }}>
                <TouchableOpacity onPress={() => { setSettingsVisible(false); router.push('/actions'); }} style={{ paddingVertical: 14, paddingHorizontal: 8, borderBottomWidth: 1, borderBottomColor: '#24394B' }}>
                  <Text style={{ color: '#EAF6FF', fontSize: 13, fontWeight: '800' }}>Action control</Text>
                  <Text style={{ color: '#7F9AAF', fontSize: 11, marginTop: 4 }}>Review available device actions and approvals</Text>
                </TouchableOpacity>
                <TouchableOpacity onPress={() => { setSettingsVisible(false); router.push('/screen-control'); }} style={{ paddingVertical: 14, paddingHorizontal: 8 }}>
                  <Text style={{ color: '#EAF6FF', fontSize: 13, fontWeight: '800' }}>Screen control</Text>
                  <Text style={{ color: '#7F9AAF', fontSize: 11, marginTop: 4 }}>Accessibility status and manual screen capture</Text>
                </TouchableOpacity>
              </View>
              <Text style={{ color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2, marginBottom: 10 }}>ABOUT NEHA</Text>
              <View style={{ backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 16, padding: 16, marginBottom: 22 }}>
                <Text style={{ color: '#B7C9D8', fontSize: 13, lineHeight: 21 }}>Neha is a personal AI assistant connected to its central backend. This page is the information area for release details, capabilities, and future updates.</Text>
              </View>
              <Text style={{ color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2, marginBottom: 10 }}>RELEASE INFORMATION</Text>
              <View style={{ backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356', borderRadius: 16, padding: 16 }}>
                <Text style={{ color: '#B7C9D8', fontSize: 13, lineHeight: 21 }}>This is the first numbered release identity. Future releases will follow Neha 02, Neha 03, and onward. Release notes and additional system information can be added here as features are completed.</Text>
              </View>
            </ScrollView>
          </SafeAreaView>
        </Modal>
        <Modal visible={loginVisible} transparent animationType="fade" onRequestClose={() => setLoginVisible(false)}>
          <View style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.82)', justifyContent: 'center', padding: 24 }}>
            <View style={{ backgroundColor: '#101D2A', borderColor: '#5CBFFF', borderWidth: 1, borderRadius: 18, padding: 20 }}>
              <Text style={{ color: '#EAF6FF', fontSize: 18, fontWeight: '800' }}>NEHA OWNER LOGIN</Text>
              <Text style={{ color: '#A9DFFF', fontSize: 15, marginTop: 14 }}>Challenge: {challengeNumber || 'Unavailable'}</Text>
              <TextInput value={loginAnswer} onChangeText={setLoginAnswer} keyboardType="number-pad" placeholder="Enter response" placeholderTextColor="#7799B2" style={{ color: '#FFFFFF', borderColor: '#38546A', borderWidth: 1, borderRadius: 10, padding: 12, marginTop: 14 }} />
              {!!loginError && <Text style={{ color: '#FF9B9B', marginTop: 10 }}>{loginError}</Text>}
              <TouchableOpacity onPress={() => { void submitLogin(); }} style={{ backgroundColor: '#8DDCFF', padding: 13, borderRadius: 10, alignItems: 'center', marginTop: 16 }}>
                <Text style={{ color: '#06111C', fontWeight: '900' }}>UNLOCK</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => setLoginVisible(false)} style={{ padding: 12, alignItems: 'center' }}>
                <Text style={{ color: '#A9DFFF' }}>CANCEL</Text>
              </TouchableOpacity>
            </View>
          </View>
        </Modal>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#05080D' },
  root: { flex: 1, backgroundColor: '#05080D' },
  header: {
    flexDirection: 'row', alignItems: 'center', paddingHorizontal: 17,
    paddingVertical: 13, backgroundColor: '#0B111A',
    borderBottomWidth: 1, borderBottomColor: '#263D50',
  },
  avatarSmall: {
    width: 43, height: 43, borderRadius: 22, backgroundColor: '#152C40',
    borderWidth: 1.5, borderColor: '#8DDCFF', alignItems: 'center', justifyContent: 'center',
  },
  avatarLetter: { color: '#D9F5FF', fontSize: 22, fontWeight: '900' },
  onlineDot: {
    position: 'absolute', right: -1, bottom: 0, width: 10, height: 10,
    borderRadius: 5, backgroundColor: '#64F5C2', borderWidth: 2, borderColor: '#05080D',
  },
  identity: { flex: 1, marginLeft: 11 },
  name: { color: '#F0F7FF', fontSize: 18, fontWeight: '800', letterSpacing: 2 },
  status: { color: '#82B5D1', fontSize: 9, marginTop: 4, letterSpacing: 1 },
  headerBtn: {
    width: 40, height: 40, borderRadius: 13, borderWidth: 1,
    borderColor: '#344E62', alignItems: 'center', justifyContent: 'center',
  },
  headerBtnText: { color: '#C6E9FF', fontSize: 21 },
  scroll: { flex: 1 },
  content: { padding: 17, paddingBottom: 24 },
  hero: { alignItems: 'center', paddingTop: 17, paddingBottom: 22 },
  outerRing: {
    width: 188, height: 188, borderRadius: 94, borderWidth: 2,
    borderColor: '#5CBFFF', alignItems: 'center', justifyContent: 'center',
    backgroundColor: '#091522',
  },
  innerRing: {
    width: 165, height: 165, borderRadius: 83, borderWidth: 1,
    borderColor: '#A8E6FF', alignItems: 'center', justifyContent: 'center',
    backgroundColor: '#14283B',
  },
  face: {
    width: 127, height: 137, borderRadius: 62, backgroundColor: '#B6C7D1',
    borderWidth: 2, borderColor: '#E0F7FF', alignItems: 'center',
    justifyContent: 'center', overflow: 'hidden',
  },
  hair: { color: '#182533', fontSize: 56, fontWeight: '900', height: 49, marginTop: -10 },
  faceEyes: { color: '#078DFF', fontSize: 22, fontWeight: '900', textShadowColor: '#00AFFF', textShadowRadius: 12 },
  faceNose: { color: '#596D7A', fontSize: 19, marginTop: -1 },
  faceMouth: { color: '#354D60', fontSize: 22, marginTop: -8 },
  ringDotTop: {
    position: 'absolute', top: 10, right: 35, width: 9, height: 9,
    borderRadius: 5, backgroundColor: '#E7FBFF',
  },
  ringDotBottom: {
    position: 'absolute', bottom: 22, left: 15, width: 6, height: 6,
    borderRadius: 3, backgroundColor: '#61BDFF',
  },
  heroName: { color: '#F1F7FF', fontSize: 25, fontWeight: '900', letterSpacing: 5, marginTop: 15 },
  heroAccent: { color: '#79CFFF' },
  heroSubtitle: { color: '#7799B2', fontSize: 9, letterSpacing: 2, marginTop: 7 },
  coreBadge: {
    flexDirection: 'row', alignItems: 'center', marginTop: 12,
    paddingHorizontal: 13, paddingVertical: 7, borderWidth: 1,
    borderColor: '#2F5D78', borderRadius: 18, backgroundColor: '#0D1A27',
  },
  blueDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: '#6AD9FF', marginRight: 8 },
  coreText: { color: '#A9DFFF', fontSize: 9, letterSpacing: 1 },
  voicePanel: {
    borderWidth: 1, borderColor: '#31546D', borderRadius: 20,
    backgroundColor: '#0B131E', padding: 16, alignItems: 'center',
  },
  panelHeading: { flexDirection: 'row', width: '100%', justifyContent: 'space-between', alignItems: 'center' },
  panelTitle: { color: '#D9F1FF', fontSize: 11, fontWeight: '800', letterSpacing: 1.4 },
  panelTag: { color: '#6CD6FF', fontSize: 9, letterSpacing: 1.2 },
  wave: { height: 39, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 3, marginTop: 7 },
  waveBar: { width: 3, borderRadius: 3, backgroundColor: '#70CFFF' },
  micOuter: {
    width: 69, height: 69, borderRadius: 35, borderWidth: 2,
    borderColor: '#BDEBFF', alignItems: 'center', justifyContent: 'center',
    backgroundColor: '#10283B', marginTop: 8,
  },
  micInner: { width: 53, height: 53, borderRadius: 27, backgroundColor: '#244C68', alignItems: 'center', justifyContent: 'center' },
  micIcon: { fontSize: 25 },
  voiceHint: { color: '#779AB5', fontSize: 9, letterSpacing: 1.5, marginTop: 10 },
  section: { color: '#88B8D2', fontSize: 10, fontWeight: '800', letterSpacing: 2, marginTop: 23, marginBottom: 12 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10 },
  module: {
    width: '48%', minHeight: 105, borderWidth: 1, borderColor: '#2B4356',
    borderRadius: 15, backgroundColor: '#0B131D', padding: 13,
  },
  moduleIcon: { color: '#8CDBFF', fontSize: 24, marginBottom: 9 },
  moduleTitle: { color: '#EDF7FF', fontSize: 12, fontWeight: '800', letterSpacing: 1 },
  moduleSub: { color: '#7F9AAF', fontSize: 10, marginTop: 5 },
  messageRow: { flexDirection: 'row', alignItems: 'flex-end', marginBottom: 13 },
  userRow: { justifyContent: 'flex-end' },
  messageBadge: {
    width: 29, height: 29, borderRadius: 15, backgroundColor: '#193B53',
    borderWidth: 1, borderColor: '#6CCBFF', alignItems: 'center',
    justifyContent: 'center', marginRight: 8,
  },
  badgeText: { color: '#D7F5FF', fontWeight: '900' },
  bubble: { maxWidth: '85%', padding: 13, borderRadius: 15 },
  nehaBubble: { backgroundColor: '#101D2A', borderWidth: 1, borderColor: '#2E5067', borderBottomLeftRadius: 4 },
  userBubble: { backgroundColor: '#173D5A', borderWidth: 1, borderColor: '#4CA5D8', borderBottomRightRadius: 4 },
  sender: { color: '#8DDAFF', fontSize: 9, fontWeight: '800', letterSpacing: 1.2, marginBottom: 6 },
  message: { color: '#EDF6FF', fontSize: 14, lineHeight: 21 },
  disclaimer: { color: '#617C91', fontSize: 8, textAlign: 'center', letterSpacing: 1.2, marginTop: 10 },
  composer: {
    flexDirection: 'row', alignItems: 'flex-end', padding: 10,
    backgroundColor: '#0B111A', borderTopWidth: 1, borderTopColor: '#263D50',
  },
  input: {
    flex: 1, minHeight: 45, maxHeight: 100, color: '#F1F8FF',
    backgroundColor: '#111D2A', borderWidth: 1, borderColor: '#38546A',
    borderRadius: 14, paddingHorizontal: 13, paddingTop: 12, paddingBottom: 10, fontSize: 14,
  },
  send: {
    width: 45, height: 45, marginLeft: 8, borderRadius: 14,
    backgroundColor: '#235578', borderWidth: 1, borderColor: '#8CDAFF',
    alignItems: 'center', justifyContent: 'center',
  },
  sendText: { color: '#F4FCFF', fontSize: 22 },
});
