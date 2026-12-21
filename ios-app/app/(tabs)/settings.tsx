import React, { useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import * as Haptics from 'expo-haptics';
import { useAppTheme } from '@/theme/useAppTheme';
import { ThemeOverride, useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { StatusPill } from '@/components/common/StatusPill';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';

const THEME_OPTIONS: ThemeOverride[] = ['system', 'light', 'dark'];

export default function SettingsScreen() {
  const palette = useAppTheme();
  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const setApiBaseUrl = useNewsEdgeStore((s) => s.setApiBaseUrl);
  const themeOverride = useNewsEdgeStore((s) => s.themeOverride);
  const setThemeOverride = useNewsEdgeStore((s) => s.setThemeOverride);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const setIncludeSynthetic = useNewsEdgeStore((s) => s.setIncludeSynthetic);
  const health = useNewsEdgeStore((s) => s.health);
  const setHealth = useNewsEdgeStore((s) => s.setHealth);
  const setSignals = useNewsEdgeStore((s) => s.setSignals);
  const setNews = useNewsEdgeStore((s) => s.setNews);

  const [urlDraft, setUrlDraft] = useState(apiBaseUrl);
  const [replayMsg, setReplayMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refreshHealth = async () => {
    setBusy(true);
    try {
      setApiBaseUrl(urlDraft.trim());
      const res = await apiClient.getHealth(urlDraft.trim());
      setHealth(res);
    } catch (err) {
      setHealth(null);
      setReplayMsg(err instanceof Error ? err.message : 'Unable to reach backend.');
    } finally {
      setBusy(false);
    }
  };

  const handleSyntheticReplay = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
    setBusy(true);
    setReplayMsg(null);
    try {
      const res = await apiClient.runSyntheticReplay(apiBaseUrl);
      setIncludeSynthetic(true);
      const [sigs, news] = await Promise.all([
        apiClient.getSignals(apiBaseUrl, { includeSynthetic: true }),
        apiClient.getNews(apiBaseUrl, { includeSynthetic: true }),
      ]);
      setSignals(sigs.items);
      setNews(news.items);
      setReplayMsg(
        `Processed ${res.fixtures_enqueued} [SYNTHETIC TEST DATA] fixtures -> ${res.pipeline_summary.signals_generated ?? 0} signals.`
      );
    } catch (err) {
      setReplayMsg(err instanceof Error ? err.message : 'Replay failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
    >
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Appearance
        </Text>
        <View style={styles.chipRow}>
          {THEME_OPTIONS.map((mode) => {
            const active = themeOverride === mode;
            return (
              <Pressable
                key={mode}
                onPress={() => setThemeOverride(mode)}
                style={[
                  styles.chip,
                  {
                    backgroundColor: active ? palette.accent : palette.surfaceElevated,
                    borderColor: active ? palette.accent : palette.surfaceBorder,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.chipText,
                    { color: active ? '#FFFFFF' : palette.textPrimary },
                  ]}
                >
                  {mode.toUpperCase()}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Backend Endpoint & Provider Health
        </Text>
        <TextInput
          value={urlDraft}
          onChangeText={setUrlDraft}
          autoCapitalize="none"
          autoCorrect={false}
          style={[
            styles.input,
            {
              backgroundColor: palette.surfaceElevated,
              borderColor: palette.surfaceBorder,
              color: palette.textPrimary,
            },
          ]}
        />
        <Pressable
          onPress={refreshHealth}
          disabled={busy}
          style={[styles.btn, { backgroundColor: palette.accent }]}
        >
          <Text style={styles.btnText}>Save & Refresh System Health</Text>
        </Pressable>

        {health ? (
          <View style={styles.pillGrid}>
            <StatusPill label={`PG: ${health.postgres}`} ok={health.postgres === 'ok'} />
            <StatusPill label={`Redis: ${health.redis}`} ok={health.redis === 'ok'} />
            <StatusPill
              label={`Benzinga: ${health.providers.benzinga_configured ? 'LIVE' : 'Unconfigured'}`}
              ok={health.providers.benzinga_configured}
              muted={!health.providers.benzinga_configured}
            />
            <StatusPill
              label={`Finnhub: ${health.providers.finnhub_configured ? 'LIVE' : 'Unconfigured'}`}
              ok={health.providers.finnhub_configured}
              muted={!health.providers.finnhub_configured}
            />
            <StatusPill
              label={`Massive: ${health.providers.massive_configured ? 'LIVE' : 'Unconfigured'}`}
              ok={health.providers.massive_configured}
              muted={!health.providers.massive_configured}
            />
            <StatusPill
              label={`OpenAI: ${health.providers.openai_configured ? 'LIVE' : 'Unconfigured'}`}
              ok={health.providers.openai_configured}
              muted={!health.providers.openai_configured}
            />
          </View>
        ) : (
          <Text style={[styles.meta, { color: palette.textTertiary }]}>
            Health status unavailable. Ensure FastAPI backend is running.
          </Text>
        )}
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <SyntheticBanner label="DEVELOPER SYNTHETIC REPLAY SANDBOX" />
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Synthetic Test Fixtures
        </Text>
        <Text style={[styles.body, { color: palette.textSecondary }]}>
          Synthetic records are always excluded from live feeds by default and strictly
          labeled [SYNTHETIC TEST DATA]. Use this sandbox to test the Redis Streams
          pipeline and all 6 signal gates before live API keys are connected.
        </Text>
        <View style={styles.switchRow}>
          <Text style={[styles.switchLabel, { color: palette.textPrimary }]}>
            Show [SYNTHETIC TEST DATA]
          </Text>
          <Switch value={includeSynthetic} onValueChange={setIncludeSynthetic} />
        </View>
        <Pressable
          onPress={handleSyntheticReplay}
          disabled={busy}
          style={[
            styles.btn,
            {
              backgroundColor: palette.surfaceElevated,
              borderColor: palette.syntheticBorder,
              borderWidth: StyleSheet.hairlineWidth,
            },
          ]}
        >
          <Text style={[styles.btnText, { color: palette.syntheticText }]}>
            Run Labeled Synthetic Pipeline Replay
          </Text>
        </Pressable>
        {replayMsg && (
          <Text style={[styles.meta, { color: palette.textSecondary }]}>{replayMsg}</Text>
        )}
      </LiquidGlassSurface>

      <Text style={[styles.footer, { color: palette.textTertiary }]}>
        NEWSEDGE AI • Min iOS Target: 26.0 • Advisory Only (Never Executes Trades)
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  card: { padding: 16, marginBottom: 14 },
  cardTitle: { fontSize: 16, fontWeight: '700', marginBottom: 8 },
  body: { fontSize: 13, lineHeight: 18, marginBottom: 12 },
  chipRow: { flexDirection: 'row', gap: 8 },
  chip: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  chipText: { fontSize: 12, fontWeight: '700' },
  input: {
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 14,
    marginBottom: 10,
  },
  btn: {
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: 'center',
    marginBottom: 12,
  },
  btnText: { color: '#FFFFFF', fontSize: 14, fontWeight: '700' },
  pillGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 12,
  },
  switchLabel: { fontSize: 14, fontWeight: '600' },
  meta: { fontSize: 12, lineHeight: 17 },
  footer: {
    textAlign: 'center',
    fontSize: 11,
    fontWeight: '600',
    marginTop: 4,
  },
});
