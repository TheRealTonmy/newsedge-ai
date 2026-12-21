import React, { useCallback, useEffect, useState } from 'react';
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
import { MonitoringDashboard } from '@/types/api';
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
  const apiAuthToken = useNewsEdgeStore((s) => s.apiAuthToken);
  const setApiAuthToken = useNewsEdgeStore((s) => s.setApiAuthToken);
  const themeOverride = useNewsEdgeStore((s) => s.themeOverride);
  const setThemeOverride = useNewsEdgeStore((s) => s.setThemeOverride);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const setIncludeSynthetic = useNewsEdgeStore((s) => s.setIncludeSynthetic);
  const health = useNewsEdgeStore((s) => s.health);
  const setHealth = useNewsEdgeStore((s) => s.setHealth);
  const setSignals = useNewsEdgeStore((s) => s.setSignals);
  const setNews = useNewsEdgeStore((s) => s.setNews);

  const [urlDraft, setUrlDraft] = useState(apiBaseUrl);
  const [tokenDraft, setTokenDraft] = useState(apiAuthToken);
  const [dashboard, setDashboard] = useState<MonitoringDashboard | null>(null);
  const [replayMsg, setReplayMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setUrlDraft(apiBaseUrl);
  }, [apiBaseUrl]);

  useEffect(() => {
    setTokenDraft(apiAuthToken);
  }, [apiAuthToken]);

  const refreshMonitoring = useCallback(async (targetUrl?: string, targetToken?: string) => {
    const base = (targetUrl ?? urlDraft).trim();
    const tok = (targetToken ?? tokenDraft).trim();
    setBusy(true);
    try {
      setApiAuthToken(tok);
      setApiBaseUrl(base);
      const [h, dash] = await Promise.all([
        apiClient.getHealth(base),
        apiClient.getMonitoringDashboard(base),
      ]);
      setHealth(h);
      setDashboard(dash);
    } catch (err) {
      setReplayMsg(err instanceof Error ? err.message : 'Unable to reach backend.');
    } finally {
      setBusy(false);
    }
  }, [setApiAuthToken, setApiBaseUrl, setHealth, tokenDraft, urlDraft]);

  useEffect(() => {
    refreshMonitoring(apiBaseUrl, apiAuthToken);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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

  const ai = dashboard?.ai_provider;

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
    >
      {/* Active AI Provider & Free-Tier Quota Monitor */}
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          AI Engine & Free-Tier Quota
        </Text>
        {ai ? (
          <>
            <View style={styles.pillGrid}>
              <StatusPill
                label={`${ai.provider_id.toUpperCase()} • ${ai.model}`}
                ok={ai.configured && ai.status !== 'invalid_api_key'}
                muted={!ai.configured}
              />
              <StatusPill
                label={ai.is_free_tier ? 'FREE TIER ($0)' : 'PAID TIER'}
                ok={ai.is_free_tier}
              />
              <StatusPill
                label={`RATE: ${ai.rate_limit_status.toUpperCase()}`}
                ok={ai.rate_limit_status === 'ok'}
              />
            </View>
            {ai.status === 'invalid_api_key' && ai.key_diagnostic?.hint ? (
              <Text style={[styles.diagHint, { color: palette.watch }]}>
                Key Diagnostic: {ai.key_diagnostic.hint}
              </Text>
            ) : null}
            <View style={styles.metricsRow}>
              <MetricBox
                label="RPD USED"
                value={ai.rpd_limit !== null ? `${ai.rpd_used}/${ai.rpd_limit}` : `${ai.rpd_used}`}
                palette={palette}
              />
              <MetricBox
                label="RPM USED"
                value={ai.rpm_limit !== null ? `${ai.rpm_used}/${ai.rpm_limit}` : `${ai.rpm_used}`}
                palette={palette}
              />
              <MetricBox
                label="DEFERRED Q"
                value={`${ai.deferred_queue_depth}`}
                palette={palette}
              />
            </View>
            <Text style={[styles.meta, { color: palette.textSecondary }]}>
              Cache Hits: {ai.cache_hits} • Batched Savings: {ai.batched_items} • Deterministic Bypasses: {ai.deterministic_bypasses} • 429s: {ai.requests_429}
            </Text>
            <Text style={[styles.meta, { color: palette.textTertiary }]}>
              Daily quota resets: {new Date(ai.quota_resets_at).toLocaleString()} (Gemini-only • No auto-switch to paid APIs)
            </Text>
          </>
        ) : (
          <Text style={[styles.meta, { color: palette.textTertiary }]}>
            Monitoring data unavailable. Ensure backend is running.
          </Text>
        )}
      </LiquidGlassSurface>

      {/* News Sources Monitoring */}
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          News Providers (Free-First)
        </Text>
        {dashboard?.news_providers.map((p) => (
          <View key={p.provider_id} style={[styles.provRow, { borderTopColor: palette.divider }]}>
            <View style={styles.provInfo}>
              <Text style={[styles.provName, { color: palette.textPrimary }]}>{p.label}</Text>
              <Text style={[styles.provSub, { color: palette.textTertiary }]}>
                {p.status.toUpperCase()} • {p.freshness_mode.toUpperCase()} • OK: {p.requests_ok} • Items: {p.items_fetched ?? 0}
                {p.last_success_at ? ` • ${new Date(p.last_success_at).toLocaleTimeString()}` : ''}
              </Text>
            </View>
            <StatusPill
              label={p.configured ? 'ON' : p.is_optional ? 'OPT' : 'OFF'}
              ok={p.configured}
              muted={!p.configured && p.is_optional}
            />
          </View>
        ))}
      </LiquidGlassSurface>

      {/* Market Data Monitoring */}
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Market Data Providers
        </Text>
        {dashboard?.market_providers.map((p) => (
          <View key={p.provider_id} style={[styles.provRow, { borderTopColor: palette.divider }]}>
            <View style={styles.provInfo}>
              <Text style={[styles.provName, { color: palette.textPrimary }]}>{p.label}</Text>
              <Text style={[styles.provSub, { color: palette.textTertiary }]}>
                {p.status.toUpperCase()} • {p.freshness_mode.toUpperCase()} • Cache Hits: {p.cache_hits ?? 0}
                {p.last_success_at ? ` • ${new Date(p.last_success_at).toLocaleTimeString()}` : ''}
              </Text>
            </View>
            <StatusPill
              label={p.configured ? 'ON' : p.is_optional ? 'OPT' : 'OFF'}
              ok={p.configured}
              muted={!p.configured && p.is_optional}
            />
          </View>
        ))}
      </LiquidGlassSurface>

      {/* Feature Limitations & Unconfigured Optional Providers */}
      {dashboard && dashboard.limitations.length > 0 && (
        <LiquidGlassSurface style={styles.card}>
          <Text style={[styles.cardTitle, { color: palette.watch }]}>
            Active Provider Limitations
          </Text>
          {dashboard.limitations.map((msg, idx) => (
            <Text key={idx} style={[styles.limitItem, { color: palette.textSecondary }]}>
              • {msg}
            </Text>
          ))}
        </LiquidGlassSurface>
      )}

      {/* Backend URL, Optional Bearer Auth & Core Health */}
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Backend Endpoint & Core Health
        </Text>
        <TextInput
          value={urlDraft}
          onChangeText={setUrlDraft}
          placeholder="https://api.newsedge.example"
          placeholderTextColor={palette.textTertiary}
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
        {/(?:127\.0\.0\.1|localhost)/i.test(apiBaseUrl) && (
          <Text style={[styles.diagHint, { color: palette.watch }]}>
            Physical iPhones cannot reach localhost. Enter your public HTTPS backend URL (e.g. https://api.yourdomain.com).
          </Text>
        )}
        <TextInput
          value={tokenDraft}
          onChangeText={setTokenDraft}
          placeholder="Optional API Bearer Token (leave blank if auth disabled)"
          placeholderTextColor={palette.textTertiary}
          secureTextEntry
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
          onPress={() => refreshMonitoring()}
          disabled={busy}
          style={[styles.btn, { backgroundColor: palette.accent }]}
        >
          <Text style={styles.btnText}>Save & Refresh Monitoring Dashboard</Text>
        </Pressable>
        {health && (
          <View style={styles.pillGrid}>
            <StatusPill label={`PG: ${health.postgres}`} ok={health.postgres === 'ok'} />
            <StatusPill label={`Redis: ${health.redis}`} ok={health.redis === 'ok'} />
            <StatusPill label={`Mode: ${health.architecture_mode || 'free_first'}`} ok />
          </View>
        )}
      </LiquidGlassSurface>

      {/* Appearance */}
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

      {/* Developer Synthetic Replay Sandbox */}
      <LiquidGlassSurface style={styles.card}>
        <SyntheticBanner label="DEVELOPER SYNTHETIC REPLAY SANDBOX" />
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Synthetic Test Fixtures
        </Text>
        <Text style={[styles.body, { color: palette.textSecondary }]}>
          Synthetic records are always excluded from live feeds by default and strictly
          labeled [SYNTHETIC TEST DATA].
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
        NEWSEDGE AI Architect • Gemini Free-First • Min iOS 26.0 • Advisory Only
      </Text>
    </ScrollView>
  );
}

function MetricBox({
  label,
  value,
  palette,
}: {
  label: string;
  value: string;
  palette: ReturnType<typeof useAppTheme>;
}) {
  return (
    <View style={[styles.metricBox, { backgroundColor: palette.surfaceElevated, borderColor: palette.surfaceBorder }]}>
      <Text style={[styles.metricLabel, { color: palette.textTertiary }]}>{label}</Text>
      <Text style={[styles.metricValue, { color: palette.textPrimary }]}>{value}</Text>
    </View>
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
  pillGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 10 },
  diagHint: { fontSize: 12, fontWeight: '600', lineHeight: 17, marginBottom: 10 },
  metricsRow: { flexDirection: 'row', gap: 8, marginBottom: 10 },
  metricBox: {
    flex: 1,
    padding: 10,
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
    alignItems: 'center',
  },
  metricLabel: { fontSize: 9, fontWeight: '700', letterSpacing: 0.4, marginBottom: 2 },
  metricValue: { fontSize: 15, fontWeight: '800', fontVariant: ['tabular-nums'] },
  provRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 9,
    borderTopWidth: StyleSheet.hairlineWidth,
    gap: 8,
  },
  provInfo: { flex: 1 },
  provName: { fontSize: 13, fontWeight: '700' },
  provSub: { fontSize: 11, marginTop: 2, fontVariant: ['tabular-nums'] },
  limitItem: { fontSize: 12, lineHeight: 18, marginBottom: 4 },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 12,
  },
  switchLabel: { fontSize: 14, fontWeight: '600' },
  meta: { fontSize: 11, lineHeight: 16, marginTop: 3 },
  footer: {
    textAlign: 'center',
    fontSize: 11,
    fontWeight: '600',
    marginTop: 4,
  },
});
