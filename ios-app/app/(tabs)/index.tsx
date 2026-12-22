import React, { useCallback, useMemo, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useRouter } from 'expo-router';
import * as Haptics from 'expo-haptics';
import { SignalType } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { SignalCard } from '@/components/cards/SignalCard';
import { StatusPill } from '@/components/common/StatusPill';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';

const FILTERS: Array<SignalType | 'ALL'> = ['ALL', 'BUY', 'BEARISH', 'WATCH', 'AVOID'];

export default function LiveSignalsScreen() {
  const palette = useAppTheme();
  const router = useRouter();
  const [refreshing, setRefreshing] = useState(false);

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const signalFilter = useNewsEdgeStore((s) => s.signalFilter);
  const setSignalFilter = useNewsEdgeStore((s) => s.setSignalFilter);
  const signals = useNewsEdgeStore((s) => s.signals);
  const setSignals = useNewsEdgeStore((s) => s.setSignals);
  const wsStatus = useNewsEdgeStore((s) => s.wsStatus);
  const lastLatencyMs = useNewsEdgeStore((s) => s.lastLatencyMs);
  const health = useNewsEdgeStore((s) => s.health);

  const visible = useMemo(
    () => signals.filter((item) => includeSynthetic || !item.is_synthetic),
    [signals, includeSynthetic]
  );

  const verdictCounts = useMemo(() => {
    const counts: Record<SignalType, number> = { BUY: 0, BEARISH: 0, WATCH: 0, AVOID: 0 };
    for (const s of visible) {
      counts[s.signal_type] = (counts[s.signal_type] ?? 0) + 1;
    }
    return counts;
  }, [visible]);

  const filtered = useMemo(() => {
    if (signalFilter === 'ALL') return visible;
    return visible.filter((item) => item.signal_type === signalFilter);
  }, [visible, signalFilter]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await apiClient.getSignals(apiBaseUrl, { includeSynthetic });
      setSignals(res.items);
    } catch {
      // Keep existing state on network error
    } finally {
      setRefreshing(false);
    }
  }, [apiBaseUrl, includeSynthetic, setSignals]);

  return (
    <View style={[styles.container, { backgroundColor: palette.background }]}>
      <View style={styles.statusRow}>
        <StatusPill
          label={
            wsStatus === 'connected'
              ? `LIVE WS${lastLatencyMs !== null ? ` • ${lastLatencyMs}ms` : ''}`
              : wsStatus === 'connecting'
              ? 'CONNECTING'
              : 'OFFLINE'
          }
          ok={wsStatus === 'connected'}
          muted={wsStatus === 'connecting'}
        />
        <StatusPill
          label={
            !health
              ? 'NO BACKEND'
              : health.providers.gemini_configured
              ? 'GEMINI FREE'
              : 'GEMINI PAUSED'
          }
          ok={Boolean(health?.providers.gemini_configured)}
          muted={!health || !health.providers.gemini_configured}
        />
      </View>

      {!health && (
        <Pressable
          onPress={() => router.push('/(tabs)/settings')}
          style={[
            styles.offlineBanner,
            {
              backgroundColor: palette.surfaceElevated,
              borderColor: palette.watch,
            },
          ]}
        >
          <Text style={[styles.offlineTitle, { color: palette.watch }]}>
            Backend Unreachable ({apiBaseUrl})
          </Text>
          <Text style={[styles.offlineBody, { color: palette.textSecondary }]}>
            {/(?:127\.0\.0\.1|localhost)/i.test(apiBaseUrl)
              ? 'An iPhone cannot reach localhost. Tap here to open System and enter your live HTTPS backend URL.'
              : 'Tap here to open System, verify your backend URL, and refresh.'}
          </Text>
        </Pressable>
      )}

      <View style={styles.summaryWrap}>
        <LiquidGlassSurface style={styles.summaryCard}>
          <View style={styles.summaryGrid}>
            <CountCell label="BUY" count={verdictCounts.BUY} color={palette.buy} />
            <CountCell label="BEARISH" count={verdictCounts.BEARISH} color={palette.bearish} />
            <CountCell label="WATCH" count={verdictCounts.WATCH} color={palette.watch} />
            <CountCell label="AVOID" count={verdictCounts.AVOID} color={palette.textSecondary} />
          </View>
          <View style={[styles.quickRow, { borderTopColor: palette.divider }]}>
            <Pressable onPress={() => router.push('/performance')} style={styles.quickBtn}>
              <Text style={[styles.quickText, { color: palette.accent }]}>Performance →</Text>
            </Pressable>
            <Pressable onPress={() => router.push('/(tabs)/news')} style={styles.quickBtn}>
              <Text style={[styles.quickText, { color: palette.accent }]}>Breaking Wire →</Text>
            </Pressable>
            <Text style={[styles.countText, { color: palette.textTertiary }]}>
              {filtered.length} shown
            </Text>
          </View>
        </LiquidGlassSurface>
      </View>

      {includeSynthetic && (
        <View style={styles.synNotice}>
          <SyntheticBanner label="SYNTHETIC REPLAY MODE ACTIVE — TEST FIXTURES SHOWN" />
        </View>
      )}

      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.filterBar}
      >
        {FILTERS.map((filter) => {
          const active = signalFilter === filter;
          return (
            <Pressable
              key={filter}
              onPress={() => {
                Haptics.selectionAsync().catch(() => undefined);
                setSignalFilter(filter);
              }}
              style={[
                styles.filterChip,
                {
                  backgroundColor: active ? palette.accent : palette.surfaceOpaque,
                  borderColor: active ? palette.accent : palette.surfaceBorder,
                },
              ]}
            >
              <Text
                style={[
                  styles.filterText,
                  { color: active ? '#FFFFFF' : palette.textSecondary },
                ]}
              >
                {filter}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      <FlatList
        data={filtered}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.listContent}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={onRefresh}
            tintColor={palette.accent}
          />
        }
        renderItem={({ item }) => (
          <SignalCard
            signal={item}
            onPress={() => router.push(`/signal/${item.id}`)}
          />
        )}
        ListEmptyComponent={
          <View
            style={[
              styles.emptyCard,
              {
                backgroundColor: palette.surfaceOpaque,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.emptyTitle, { color: palette.textPrimary }]}>
              Awaiting Live Verified Signals
            </Text>
            <Text style={[styles.emptyBody, { color: palette.textSecondary }]}>
              No live signals have been emitted yet. NEWSEDGE AI never displays invented
              news or prices. Free SEC EDGAR, Company IR, RSS wires, and Yahoo/CNBC market
              data run with zero paid keys; set GEMINI_API_KEY on the backend to enable
              free-tier AI catalyst analysis, or use the Synthetic Replay Sandbox in System.
            </Text>
          </View>
        }
      />
    </View>
  );
}

function CountCell({
  label,
  count,
  color,
}: {
  label: string;
  count: number;
  color: string;
}) {
  return (
    <View style={styles.countCell}>
      <Text style={[styles.countValue, { color }]}>{count}</Text>
      <Text style={[styles.countLabel, { color }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingTop: 6,
    paddingBottom: 8,
  },
  offlineBanner: {
    marginHorizontal: 16,
    marginBottom: 10,
    paddingHorizontal: 14,
    paddingVertical: 11,
    borderRadius: 14,
    borderWidth: StyleSheet.hairlineWidth,
  },
  offlineTitle: {
    fontSize: 13,
    fontWeight: '700',
    marginBottom: 3,
  },
  offlineBody: {
    fontSize: 12,
    lineHeight: 17,
  },
  summaryWrap: {
    paddingHorizontal: 16,
    marginBottom: 10,
  },
  summaryCard: {
    paddingHorizontal: 12,
    paddingTop: 12,
    paddingBottom: 10,
  },
  summaryGrid: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: 10,
  },
  countCell: {
    flex: 1,
    alignItems: 'center',
  },
  countValue: {
    fontSize: 20,
    fontWeight: '800',
    fontVariant: ['tabular-nums'],
  },
  countLabel: {
    fontSize: 10,
    fontWeight: '700',
    letterSpacing: 0.4,
    marginTop: 2,
  },
  quickRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingTop: 8,
  },
  quickBtn: {
    paddingVertical: 2,
  },
  quickText: {
    fontSize: 12,
    fontWeight: '700',
  },
  countText: {
    fontSize: 12,
    fontWeight: '600',
    fontVariant: ['tabular-nums'],
  },
  synNotice: {
    paddingHorizontal: 16,
  },
  filterBar: {
    paddingHorizontal: 16,
    paddingBottom: 12,
    gap: 8,
  },
  filterChip: {
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  filterText: {
    fontSize: 12,
    fontWeight: '700',
    letterSpacing: 0.4,
  },
  listContent: {
    paddingHorizontal: 16,
    paddingBottom: 32,
  },
  emptyCard: {
    marginTop: 24,
    padding: 20,
    borderRadius: 18,
    borderWidth: StyleSheet.hairlineWidth,
  },
  emptyTitle: {
    fontSize: 16,
    fontWeight: '700',
    marginBottom: 8,
  },
  emptyBody: {
    fontSize: 13,
    lineHeight: 19,
  },
});
