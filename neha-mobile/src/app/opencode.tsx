import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator, Alert, KeyboardAvoidingView, Platform, ScrollView,
  StatusBar, StyleSheet, Text, TextInput, TouchableOpacity, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useRouter } from 'expo-router';

const OPENCODE_URL = (process.env.EXPO_PUBLIC_OPENCODE_URL?.trim() || 'http://127.0.0.1:52031').replace(/\/+$/, '');
const OPENCODE_USERNAME = process.env.EXPO_PUBLIC_OPENCODE_USERNAME?.trim() || 'opencode';
const OPENCODE_PASSWORD = process.env.EXPO_PUBLIC_OPENCODE_PASSWORD || '';

function encodeBase64(value: string): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  let output = '';
  for (let i = 0; i < value.length; i += 3) {
    const a = value.charCodeAt(i);
    const hasB = i + 1 < value.length;
    const hasC = i + 2 < value.length;
    const b = hasB ? value.charCodeAt(i + 1) : 0;
    const c = hasC ? value.charCodeAt(i + 2) : 0;
    if (a > 127 || b > 127 || c > 127) throw new Error('OpenCode credentials must use ASCII characters.');
    output += alphabet[a >> 2];
    output += alphabet[((a & 3) << 4) | (b >> 4)];
    output += hasB ? alphabet[((b & 15) << 2) | (c >> 6)] : '=';
    output += hasC ? alphabet[c & 63] : '=';
  }
  return output;
}

type Session = { id: string; title?: string; time?: { updated?: number } };
type ChatMessage = { id: string; role: 'user' | 'assistant'; text: string };

function messageText(item: any): string {
  if (!Array.isArray(item?.parts)) return '';
  return item.parts.filter((part: any) => part?.type === 'text' && typeof part.text === 'string')
    .map((part: any) => part.text).join('\n').trim();
}

export default function OpenCodeScreen() {
  const router = useRouter();
  const [status, setStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [version, setVersion] = useState('');
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sessionId, setSessionId] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [projectName, setProjectName] = useState('Current OpenCode project');

  const request = useCallback(async (path: string, init?: RequestInit) => {
    const response = await fetch(`${OPENCODE_URL}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(OPENCODE_PASSWORD ? { Authorization: `Basic ${encodeBase64(`${OPENCODE_USERNAME}:${OPENCODE_PASSWORD}`)}` } : {}), ...(init?.headers || {}) },
    });
    const raw = await response.text();
    let data: any = null;
    try { data = raw ? JSON.parse(raw) : null; } catch { /* surfaced below */ }
    if (!response.ok) {
      if (response.status === 401) {
        throw new Error('OpenCode authentication required. Set EXPO_PUBLIC_OPENCODE_PASSWORD in neha-mobile/.env, then restart Expo.');
      }
      throw new Error(data?.message || data?.error || `OpenCode returned HTTP ${response.status}`);
    }
    return data;
  }, []);

  const refresh = useCallback(async () => {
    setStatus('checking');
    setError('');
    try {
      const health = await request('/api/info');
      setVersion(typeof health?.version === 'string' ? health.version : '');
      const [sessionData, projectData] = await Promise.all([
        request('/api/session?limit=30'),
        request('/api/project').catch(() => null),
      ]);
      const list = Array.isArray(sessionData) ? sessionData : Array.isArray(sessionData?.items) ? sessionData.items : Array.isArray(sessionData?.sessions) ? sessionData.sessions : [];
      setSessions(list);
      if (projectData?.name) setProjectName(String(projectData.name));
      setStatus('online');
      if (!sessionId && list.length > 0) {
        setSessionId(list[0].id);
      }
    } catch (e) {
      setStatus('offline');
      setError(e instanceof Error ? e.message : 'Cannot reach OpenCode service.');
    }
  }, [request, sessionId]);

  const loadMessages = useCallback(async (id: string) => {
    if (!id) { setMessages([]); return; }
    try {
      const data = await request(`/api/session/${encodeURIComponent(id)}/message?limit=40`);
      const rows = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : Array.isArray(data?.messages) ? data.messages : [];
      setMessages(rows.map((row: any, index: number): ChatMessage => ({
        id: String(row?.info?.id || index),
        role: row?.info?.role === 'user' ? 'user' : 'assistant',
        text: messageText(row),
      })).filter((row: ChatMessage) => row.text));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load session messages.');
    }
  }, [request]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { void loadMessages(sessionId); }, [sessionId, loadMessages]);

  async function newSession() {
    setBusy(true);
    setError('');
    try {
      const created = await request('/api/session', {
        method: 'POST',
        body: JSON.stringify({ title: 'Neha OpenCode session' }),
      });
      const session = created?.data ?? created;
      if (!session?.id) throw new Error('OpenCode did not return a session ID.');
      setSessions(current => [session, ...current]);
      setSessionId(session.id);
      setMessages([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not create a session.');
    } finally { setBusy(false); }
  }

  async function send() {
    const prompt = input.trim();
    if (!prompt || busy) return;
    setBusy(true);
    setError('');
    setInput('');
    setMessages(current => [...current, { id: String(Date.now()), role: 'user', text: prompt }]);
    try {
      let activeId = sessionId;
      if (!activeId) {
        const created = await request('/api/session', {
          method: 'POST',
          body: JSON.stringify({ title: prompt.slice(0, 60) || 'Neha OpenCode session' }),
        });
        const session = created?.data ?? created;
        if (!session?.id) throw new Error('Could not create an OpenCode session.');
        activeId = session.id;
        setSessionId(activeId);
        setSessions(current => [session, ...current]);
      }
      await request(`/api/session/${encodeURIComponent(activeId)}/prompt`, {
        method: 'POST',
        body: JSON.stringify({
          agent: 'plan',
          parts: [{ type: 'text', text: prompt }],
        }),
      });
      await request(`/api/experimental/session/${encodeURIComponent(activeId)}/wait`, { method: 'POST' });
      await loadMessages(activeId);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Message could not be sent.');
      setMessages(current => [...current, { id: String(Date.now()) + '-error', role: 'assistant', text: 'I could not complete that request. Check the service connection and try again.' }]);
    } finally { setBusy(false); }
  }

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar barStyle="light-content" />
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={styles.header}>
          <TouchableOpacity onPress={() => router.back()} style={styles.back}><Text style={styles.backText}>‹</Text></TouchableOpacity>
          <View style={styles.identity}>
            <Text style={styles.eyebrow}>NEHA • CODING WORKSPACE</Text>
            <Text style={styles.title}>OPENCODE</Text>
          </View>
          <View style={[styles.dot, status === 'online' ? styles.dotOn : status === 'offline' ? styles.dotOff : styles.dotWait]} />
        </View>

        <View style={styles.statusCard}>
          <View style={styles.statusLine}>
            <Text style={styles.statusLabel}>SERVICE</Text>
            <Text style={[styles.statusValue, status === 'online' ? styles.good : styles.bad]}>
              {status === 'online' ? 'CONNECTED' : status === 'checking' ? 'CONNECTING…' : 'OFFLINE'}
            </Text>
          </View>
          <Text style={styles.muted}>{OPENCODE_URL}{version ? `  •  v${version}` : ''}</Text>
          <Text style={styles.project}>PROJECT  ·  {projectName}</Text>
          {status !== 'online' && <TouchableOpacity onPress={() => void refresh()} style={styles.retry}><Text style={styles.retryText}>RETRY CONNECTION</Text></TouchableOpacity>}
        </View>

        <View style={styles.tabs}>
          <Text style={styles.activeTab}>CHAT</Text>
          <Text style={styles.inactiveTab}>FILES · TERMINAL · RUNS</Text>
          <TouchableOpacity onPress={() => void newSession()} disabled={busy || status !== 'online'}><Text style={styles.newText}>＋ NEW</Text></TouchableOpacity>
        </View>

        <View style={styles.sessionStrip}>
          <Text style={styles.sectionLabel}>RECENT SESSIONS</Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false}>
            {sessions.slice(0, 12).map(item => (
              <TouchableOpacity key={item.id} onPress={() => setSessionId(item.id)} style={[styles.sessionChip, sessionId === item.id && styles.sessionSelected]}>
                <Text numberOfLines={1} style={styles.sessionText}>{item.title || item.id.slice(0, 12)}</Text>
              </TouchableOpacity>
            ))}
            {sessions.length === 0 && <Text style={styles.muted}>No sessions loaded</Text>}
          </ScrollView>
        </View>

        {!!error && <View style={styles.errorBox}><Text style={styles.errorText}>{error}</Text></View>}

        <ScrollView style={styles.chat} contentContainerStyle={styles.chatContent}>
          {messages.length === 0 && (
            <View style={styles.empty}>
              <Text style={styles.emptyIcon}>⌘</Text>
              <Text style={styles.emptyTitle}>Your coding workspace</Text>
              <Text style={styles.emptyText}>Ask OpenCode to inspect a project, explain code, or plan an implementation. Plan mode is enabled by default and is read-only.</Text>
            </View>
          )}
          {messages.map(item => (
            <View key={item.id} style={[styles.bubble, item.role === 'user' ? styles.userBubble : styles.assistantBubble]}>
              <Text style={styles.sender}>{item.role === 'user' ? 'YOU' : 'OPENCODE · PLAN'}</Text>
              <Text selectable style={styles.message}>{item.text}</Text>
            </View>
          ))}
          {busy && <View style={styles.loading}><ActivityIndicator color="#8DDAFF" /><Text style={styles.muted}>OpenCode is working…</Text></View>}
        </ScrollView>

        <View style={styles.notice}><Text style={styles.noticeText}>READ-ONLY PLAN AGENT · NO BUILD OR SHELL EXECUTION FROM THIS SCREEN</Text></View>
        <View style={styles.composer}>
          <TextInput
            value={input} onChangeText={setInput} placeholder="Ask OpenCode about your project…"
            placeholderTextColor="#71899D" multiline maxLength={6000} style={styles.input}
            editable={status === 'online' && !busy}
          />
          <TouchableOpacity onPress={() => void send()} disabled={!input.trim() || busy || status !== 'online'} style={[styles.send, (!input.trim() || busy || status !== 'online') && styles.sendDisabled]}>
            <Text style={styles.sendText}>➤</Text>
          </TouchableOpacity>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#05080D' },
  flex: { flex: 1 },
  header: { flexDirection: 'row', alignItems: 'center', padding: 16, backgroundColor: '#0B111A', borderBottomWidth: 1, borderBottomColor: '#263D50' },
  back: { width: 40, height: 40, borderRadius: 13, borderWidth: 1, borderColor: '#344E62', alignItems: 'center', justifyContent: 'center', marginRight: 12 },
  backText: { color: '#C6E9FF', fontSize: 30, lineHeight: 34 },
  identity: { flex: 1 },
  eyebrow: { color: '#79CFFF', fontSize: 9, letterSpacing: 1.5, fontWeight: '800' },
  title: { color: '#F0F7FF', fontSize: 19, fontWeight: '900', letterSpacing: 2, marginTop: 3 },
  dot: { width: 10, height: 10, borderRadius: 5 },
  dotOn: { backgroundColor: '#64F5C2' },
  dotOff: { backgroundColor: '#FF7777' },
  dotWait: { backgroundColor: '#E6BD68' },
  statusCard: { margin: 14, padding: 14, borderRadius: 16, borderWidth: 1, borderColor: '#31546D', backgroundColor: '#0B131E' },
  statusLine: { flexDirection: 'row', justifyContent: 'space-between' },
  statusLabel: { color: '#8CB1C9', fontSize: 10, letterSpacing: 1.5, fontWeight: '800' },
  statusValue: { fontSize: 10, fontWeight: '900', letterSpacing: 1.2 },
  good: { color: '#64F5C2' },
  bad: { color: '#FF9B9B' },
  muted: { color: '#7F9AAF', fontSize: 10, marginTop: 6 },
  project: { color: '#BBD7E8', fontSize: 10, marginTop: 10, letterSpacing: 0.7 },
  retry: { alignSelf: 'flex-start', marginTop: 10, paddingVertical: 7, paddingHorizontal: 10, borderWidth: 1, borderColor: '#4B7895', borderRadius: 9 },
  retryText: { color: '#A9DFFF', fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  tabs: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#1F3547', gap: 14 },
  activeTab: { color: '#8DDAFF', fontSize: 10, fontWeight: '900', letterSpacing: 1.2 },
  inactiveTab: { color: '#60788C', fontSize: 9, flex: 1, letterSpacing: 0.7 },
  newText: { color: '#8DDAFF', fontSize: 10, fontWeight: '900' },
  sessionStrip: { paddingHorizontal: 14, paddingTop: 12, paddingBottom: 5 },
  sectionLabel: { color: '#789BB2', fontSize: 9, letterSpacing: 1.4, fontWeight: '800', marginBottom: 8 },
  sessionChip: { maxWidth: 160, paddingVertical: 8, paddingHorizontal: 11, borderRadius: 10, borderWidth: 1, borderColor: '#293F51', marginRight: 7, backgroundColor: '#0B131D' },
  sessionSelected: { borderColor: '#69CFFF', backgroundColor: '#10283B' },
  sessionText: { color: '#C9DFED', fontSize: 10 },
  errorBox: { marginHorizontal: 14, marginTop: 7, padding: 10, borderRadius: 10, backgroundColor: '#30191D', borderWidth: 1, borderColor: '#74404A' },
  errorText: { color: '#FFC1C7', fontSize: 11 },
  chat: { flex: 1 },
  chatContent: { padding: 14, paddingBottom: 24, flexGrow: 1 },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 26, minHeight: 220 },
  emptyIcon: { color: '#8DDAFF', fontSize: 45, marginBottom: 12 },
  emptyTitle: { color: '#EAF6FF', fontSize: 17, fontWeight: '800' },
  emptyText: { color: '#819BAF', fontSize: 12, lineHeight: 19, textAlign: 'center', marginTop: 9 },
  bubble: { padding: 13, borderRadius: 15, marginBottom: 12, maxWidth: '94%' },
  userBubble: { alignSelf: 'flex-end', backgroundColor: '#173D5A', borderWidth: 1, borderColor: '#4CA5D8', borderBottomRightRadius: 4 },
  assistantBubble: { alignSelf: 'flex-start', backgroundColor: '#101D2A', borderWidth: 1, borderColor: '#2E5067', borderBottomLeftRadius: 4 },
  sender: { color: '#8DDAFF', fontSize: 9, fontWeight: '900', letterSpacing: 1.2, marginBottom: 7 },
  message: { color: '#EDF6FF', fontSize: 13, lineHeight: 20 },
  loading: { flexDirection: 'row', alignItems: 'center', gap: 9, padding: 10 },
  notice: { paddingVertical: 7, paddingHorizontal: 12, borderTopWidth: 1, borderTopColor: '#24394B', backgroundColor: '#09121B' },
  noticeText: { color: '#7799B2', fontSize: 8, textAlign: 'center', letterSpacing: 0.6 },
  composer: { flexDirection: 'row', alignItems: 'flex-end', padding: 10, backgroundColor: '#0B111A', borderTopWidth: 1, borderTopColor: '#263D50' },
  input: { flex: 1, minHeight: 45, maxHeight: 110, color: '#F1F8FF', backgroundColor: '#111D2A', borderWidth: 1, borderColor: '#38546A', borderRadius: 14, paddingHorizontal: 13, paddingTop: 12, paddingBottom: 10, fontSize: 13 },
  send: { width: 45, height: 45, marginLeft: 8, borderRadius: 14, backgroundColor: '#235578', borderWidth: 1, borderColor: '#8CDAFF', alignItems: 'center', justifyContent: 'center' },
  sendDisabled: { opacity: 0.4 },
  sendText: { color: '#F4FCFF', fontSize: 22 },
});
