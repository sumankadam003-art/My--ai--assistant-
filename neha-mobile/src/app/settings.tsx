import Constants from 'expo-constants';
import { router } from 'expo-router';
import React from 'react';
import {
  SafeAreaView, ScrollView, StatusBar, StyleSheet, Text, TouchableOpacity, View,
} from 'react-native';

const releaseName = String(Constants.expoConfig?.extra?.nehaReleaseName ?? 'Neha 01');
const appVersion = Constants.expoConfig?.version ?? 'Unknown';
const androidPackage = Constants.expoConfig?.android?.package ?? 'Unknown';

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={s.infoRow}>
      <Text style={s.infoLabel}>{label}</Text>
      <Text style={s.infoValue}>{value}</Text>
    </View>
  );
}

export default function SettingsScreen() {
  return (
    <SafeAreaView style={s.safe}>
      <StatusBar barStyle="light-content" />
      <ScrollView contentContainerStyle={s.content}>
        <View style={s.header}>
          <TouchableOpacity onPress={() => router.back()} style={s.backButton}>
            <Text style={s.backText}>‹</Text>
          </TouchableOpacity>
          <View>
            <Text style={s.eyebrow}>SYSTEM CONTROL</Text>
            <Text style={s.title}>NEHA SETTINGS</Text>
          </View>
        </View>

        <View style={s.heroCard}>
          <View style={s.avatar}><Text style={s.avatarText}>N</Text></View>
          <Text style={s.releaseName}>{releaseName}</Text>
          <Text style={s.subtitle}>PERSONAL INTELLIGENCE SYSTEM</Text>
        </View>

        <Text style={s.sectionTitle}>NEHA INFORMATION</Text>
        <View style={s.card}>
          <InfoRow label="Release identity" value={releaseName} />
          <View style={s.separator} />
          <InfoRow label="App version" value={appVersion} />
          <View style={s.separator} />
          <InfoRow label="Android package" value={androidPackage} />
        </View>

        <Text style={s.sectionTitle}>ABOUT NEHA</Text>
        <View style={s.card}>
          <Text style={s.bodyText}>
            Neha is a personal AI assistant connected to its central backend. This page is the
            official information area for release details, capabilities, and future updates.
          </Text>
        </View>

        <Text style={s.sectionTitle}>RELEASE INFORMATION</Text>
        <View style={s.card}>
          <Text style={s.bodyText}>
            This is the first numbered release identity. Future releases will follow the sequence
            Neha 02, Neha 03, and onward. Release notes and additional system information can be
            added here as features are completed.
          </Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#05080D' },
  content: { padding: 18, paddingBottom: 36 },
  header: { flexDirection: 'row', alignItems: 'center', marginBottom: 24, gap: 14 },
  backButton: {
    width: 42, height: 42, borderRadius: 13, borderWidth: 1, borderColor: '#38546A',
    alignItems: 'center', justifyContent: 'center', backgroundColor: '#0B131D',
  },
  backText: { color: '#C6E9FF', fontSize: 32, lineHeight: 34, marginTop: -4 },
  eyebrow: { color: '#79CFFF', fontSize: 9, letterSpacing: 2, fontWeight: '800' },
  title: { color: '#F0F7FF', fontSize: 19, fontWeight: '900', letterSpacing: 1.5, marginTop: 4 },
  heroCard: {
    alignItems: 'center', padding: 24, borderRadius: 20, borderWidth: 1,
    borderColor: '#31546D', backgroundColor: '#0B131E', marginBottom: 24,
  },
  avatar: {
    width: 64, height: 64, borderRadius: 32, borderWidth: 1.5, borderColor: '#8DDCFF',
    backgroundColor: '#152C40', alignItems: 'center', justifyContent: 'center',
  },
  avatarText: { color: '#D9F5FF', fontSize: 31, fontWeight: '900' },
  releaseName: { color: '#F1F7FF', fontSize: 24, fontWeight: '900', letterSpacing: 2, marginTop: 14 },
  subtitle: { color: '#82B5D1', fontSize: 9, letterSpacing: 1.5, marginTop: 7 },
  sectionTitle: {
    color: '#88B8D2', fontSize: 10, fontWeight: '900', letterSpacing: 2,
    marginBottom: 10, marginTop: 4,
  },
  card: {
    backgroundColor: '#0B131D', borderWidth: 1, borderColor: '#2B4356',
    borderRadius: 16, padding: 16, marginBottom: 22,
  },
  infoRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12, paddingVertical: 9 },
  infoLabel: { color: '#7F9AAF', fontSize: 12, flex: 1 },
  infoValue: { color: '#EAF6FF', fontSize: 12, fontWeight: '800', textAlign: 'right', flex: 1 },
  separator: { height: 1, backgroundColor: '#24394B' },
  bodyText: { color: '#B7C9D8', fontSize: 13, lineHeight: 21 },
});
