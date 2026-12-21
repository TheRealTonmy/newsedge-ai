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

  const filtered = useMemo(() => {
    return signals.filter((item) => {
      if (!includeSynthetic && item.is_synthetic) return false;
      if (signalFilter !== 'ALL' && item.signal_type !== signalFilter) return false;
      return true;
    });
  }, [signals, includeSynthetic, signalFilter]);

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
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <Pressable
            onPress={() => router.push('/performance')}
            style={[
              styles.filterChip,
              {
                paddingHorizontal: 10,
                paddingVertical: 4,
                backgroundColor: palette.surfaceOpaque,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.filterText, { color: palette.accent }]}>Performance</Text>
          </Pressable>
          <Text style={[styles.countText, { color: palette.textTertiary }]}>
            {filtered.length} signals
          </Text>
        </View>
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
