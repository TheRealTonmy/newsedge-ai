import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useRouter } from 'expo-router';
import { SignalPerformanceResponse } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SignalBadge } from '@/components/badges/SignalBadge';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';

export default function SignalPerformanceScreen() {
  const palette = useAppTheme();
  const router = useRouter();
  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);

  const [perf, setPerf] = useState<SignalPerformanceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadPerf = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await apiClient.getSignalPerformance(apiBaseUrl, {
          includeSynthetic: false,
          minMaturityMinutes: 5,
        });
        setPerf(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Unable to load performance data.');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [apiBaseUrl]
  );

  useEffect(() => {
    loadPerf(false);
  }, [loadPerf]);

  if (loading && !perf) {
    return (
      <View style={[styles.center, { backgroundColor: palette.background }]}>
        <ActivityIndicator color={palette.accent} />
      </View>
    );
  }

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={() => loadPerf(true)}
          tintColor={palette.accent}
        />
      }
    >
      {includeSynthetic && (
        <SyntheticBanner label="LIVE STATS ONLY — Synthetic test events are permanently excluded from performance statistics. Observational tracking is not a backtest and does not claim profitability." />
      )}

      {error ? (
        <LiquidGlassSurface style={styles.card}>
          <Text style={[styles.title, { color: palette.bearish }]}>Unable to Load</Text>
          <Text style={[styles.body, { color: palette.textSecondary }]}>{error}</Text>
        </LiquidGlassSurface>
      ) : null}

      {perf && (
        <>
          <LiquidGlassSurface style={styles.card}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <Text style={[styles.title, { color: palette.textPrimary, marginBottom: 0 }]}>
                Historical Signal Performance
              </Text>
              {perf.look_ahead_guard_enforced ? (
                <Text style={[styles.meta, { color: palette.buy, fontWeight: '700' }]}>
                  NO LOOK-AHEAD
                </Text>
              ) : null}
            </View>
            <Text style={[styles.body, { color: palette.textSecondary }]}>
              {perf.methodology_note}
            </Text>
            {perf.slippage_model_note ? (
              <Text style={[styles.body, { color: palette.textTertiary, marginTop: 6 }]}>
                {perf.slippage_model_note}
              </Text>
            ) : null}
            <View style={styles.summaryRow}>
              <StatPill label="Total Signals" value={String(perf.total_signals)} palette={palette} />
              <StatPill
                label="Matured (>=5m)"
                value={String(perf.evaluated_signals)}
                palette={palette}
              />
            </View>
          </LiquidGlassSurface>

          <LiquidGlassSurface style={styles.card}>
            <Text style={[styles.title, { color: palette.textPrimary }]}>
              Breakdown by Verdict
            </Text>
            {perf.by_verdict.map((row) => (
              <View
                key={row.signal_type}
                style={[styles.verdictRow, { borderTopColor: palette.divider }]}
              >
                <View style={styles.verdictLeft}>
                  <SignalBadge type={row.signal_type} />
                  <Text style={[styles.meta, { color: palette.textTertiary }]}>
                    {row.evaluated_count}/{row.total_count} matured • ~{(row.assumed_round_trip_cost_bps ?? 20).toFixed(0)}bps cost
                  </Text>
                </View>
                <View style={styles.verdictRight}>
                  <Text style={[styles.metric, { color: palette.textPrimary }]}>
                    Gross:{' '}
                    {row.avg_return_pct !== null
                      ? `${row.avg_return_pct >= 0 ? '+' : ''}${row.avg_return_pct.toFixed(2)}%`
                      : 'Insufficient history'}
                  </Text>
                  <Text style={[styles.meta, { color: palette.textSecondary }]}>
                    Net:{' '}
                    {row.avg_net_return_pct != null
                      ? `${row.avg_net_return_pct >= 0 ? '+' : ''}${row.avg_net_return_pct.toFixed(2)}%`
                      : '—'}{' '}
                    • Hit:{' '}
                    {row.net_hit_rate_pct != null
                      ? `${row.net_hit_rate_pct.toFixed(1)}%`
                      : row.directional_hit_rate_pct !== null
                      ? `${row.directional_hit_rate_pct.toFixed(1)}%`
                      : '—'}
                  </Text>
                </View>
              </View>
            ))}
          </LiquidGlassSurface>

          <LiquidGlassSurface style={styles.card}>
            <Text style={[styles.title, { color: palette.textPrimary }]}>
              Recent Recorded Signal Outcomes
            </Text>
            {perf.recent_outcomes.length === 0 ? (
              <Text style={[styles.body, { color: palette.textTertiary }]}>
                No signals recorded yet. Live outcomes appear automatically as verified
                post-signal market snapshots are captured.
              </Text>
            ) : (
              perf.recent_outcomes.map((item) => (
                <Pressable
                  key={item.signal_id}
                  onPress={() => router.push(`/signal/${item.signal_id}`)}
                  style={[styles.outcomeRow, { borderTopColor: palette.divider }]}
                >
                  <View style={{ flex: 1 }}>
                    <View style={styles.symLine}>
                      <Text style={[styles.symbol, { color: palette.textPrimary }]}>
                        ${item.symbol}
                      </Text>
                      <SignalBadge type={item.signal_type} score={item.composite_score} />
                    </View>
                    <Text style={[styles.meta, { color: palette.textTertiary }]}>
                      {item.risk_level} RISK • {item.time_horizon.replace(/_/g, ' ')}
                      {item.is_synthetic ? ' • [SYNTHETIC]' : ''}
                    </Text>
                  </View>
                  <View style={styles.verdictRight}>
                    {item.status === 'evaluated' && item.return_pct !== null ? (
                      <>
                        <Text
                          style={[
                            styles.metric,
                            {
                              color:
                                (item.net_return_pct ?? item.return_pct) >= 0
                                  ? palette.buy
                                  : palette.bearish,
                            },
                          ]}
                        >
                          {item.return_pct >= 0 ? '+' : ''}
                          {item.return_pct.toFixed(2)}%
                          {item.net_return_pct != null
                            ? ` (net ${item.net_return_pct >= 0 ? '+' : ''}${item.net_return_pct.toFixed(2)}%)`
                            : ''}
                        </Text>
                        <Text style={[styles.meta, { color: palette.textTertiary }]}>
                          ${item.entry_price?.toFixed(2)} → ${item.latest_price?.toFixed(2)} (
                          {item.elapsed_minutes}m
                          {item.estimated_cost_bps != null ? ` • -${item.estimated_cost_bps.toFixed(0)}bps` : ''})
                        </Text>
                      </>
                    ) : (
                      <Text style={[styles.meta, { color: palette.textTertiary }]}>
                        {item.status === 'awaiting_post_snapshot'
                          ? `Pending (${item.entry_price ? `$${item.entry_price.toFixed(2)}` : 'n/a'})`
                          : 'No entry tape'}
                      </Text>
                    )}
                  </View>
                </Pressable>
              ))
            )}
          </LiquidGlassSurface>
        </>
      )}
    </ScrollView>
  );
}

function StatPill({
  label,
  value,
  palette,
}: {
  label: string;
  value: string;
  palette: ReturnType<typeof useAppTheme>;
}) {
  return (
    <View
      style={[
        styles.statPill,
        {
          backgroundColor: palette.surfaceElevated,
          borderColor: palette.surfaceBorder,
        },
      ]}
    >
      <Text style={[styles.statLabel, { color: palette.textTertiary }]}>{label}</Text>
      <Text style={[styles.statVal, { color: palette.textPrimary }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center' },
  card: { padding: 16, marginBottom: 14 },
  title: { fontSize: 16, fontWeight: '700', marginBottom: 8 },
  body: { fontSize: 12, lineHeight: 18 },
  summaryRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  statPill: {
    flex: 1,
    padding: 10,
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
  },
  statLabel: { fontSize: 11, fontWeight: '600' },
  statVal: { fontSize: 18, fontWeight: '800', marginTop: 2, fontVariant: ['tabular-nums'] },
  verdictRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: 10,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  verdictLeft: { gap: 4 },
  verdictRight: { alignItems: 'flex-end' },
  metric: { fontSize: 13, fontWeight: '700', fontVariant: ['tabular-nums'] },
  meta: { fontSize: 11, fontWeight: '500', marginTop: 2 },
  outcomeRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: 10,
    borderTopWidth: StyleSheet.hairlineWidth,
    gap: 8,
  },
  symLine: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  symbol: { fontSize: 15, fontWeight: '800' },
});
