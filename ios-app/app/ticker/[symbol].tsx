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
import { useLocalSearchParams, useRouter } from 'expo-router';
import { TickerOverview } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SignalCard } from '@/components/cards/SignalCard';
import { NewsCard } from '@/components/cards/NewsCard';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';
import { FreshnessBadge } from '@/components/badges/FreshnessBadge';

export default function TickerDetailScreen() {
  const { symbol } = useLocalSearchParams<{ symbol: string }>();
  const router = useRouter();
  const palette = useAppTheme();

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const deviceId = useNewsEdgeStore((s) => s.deviceId);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const watchlist = useNewsEdgeStore((s) => s.watchlist);
  const setWatchlist = useNewsEdgeStore((s) => s.setWatchlist);

  const [overview, setOverview] = useState<TickerOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sym = (symbol || '').toUpperCase();
  const isWatched = watchlist.some((w) => w.symbol === sym);

  const load = useCallback(async (isRefresh = false) => {
    if (!sym) return;
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getTickerOverview(apiBaseUrl, sym, includeSynthetic);
      setOverview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load ticker.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [apiBaseUrl, includeSynthetic, sym]);

  useEffect(() => {
    load(false);
  }, [load]);

  const toggleWatch = async () => {
    try {
      if (isWatched) {
        await apiClient.removeFromWatchlist(apiBaseUrl, deviceId, sym);
      } else {
        await apiClient.addToWatchlist(apiBaseUrl, deviceId, sym);
      }
      const next = await apiClient.getWatchlist(apiBaseUrl, deviceId);
      setWatchlist(next);
    } catch {
      // Ignore transient network error
    }
  };

  if (loading && !overview) {
    return (
      <View style={[styles.center, { backgroundColor: palette.background }]}>
        <ActivityIndicator color={palette.accent} />
      </View>
    );
  }

  if (!overview || error) {
    return (
      <View style={[styles.center, { backgroundColor: palette.background }]}>
        <Text style={[styles.emptyText, { color: palette.textSecondary }]}>
          {error || 'Ticker not found.'}
        </Text>
      </View>
    );
  }

  const snap = overview.latest_snapshot;
  const snapTimestamp = snap?.as_of_timestamp || snap?.captured_at || null;

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={() => load(true)}
          tintColor={palette.accent}
        />
      }
    >
      <LiquidGlassSurface style={styles.card}>
        <View style={styles.headerRow}>
          <View style={styles.titleCol}>
            <Text style={[styles.symbol, { color: palette.textPrimary }]}>
              ${overview.ticker.symbol}
            </Text>
            <Text style={[styles.company, { color: palette.textSecondary }]}>
              {overview.ticker.company_name}
            </Text>
            <Text style={[styles.meta, { color: palette.textTertiary }]}>
              {overview.ticker.exchange} • {overview.ticker.sector || 'US Equity'}
            </Text>
          </View>
          <Pressable
            onPress={toggleWatch}
            style={[
              styles.watchBtn,
              {
                backgroundColor: isWatched ? palette.accent : palette.surfaceElevated,
                borderColor: isWatched ? palette.accent : palette.surfaceBorder,
              },
            ]}
          >
            <Text
              style={[
                styles.watchBtnText,
                { color: isWatched ? '#FFFFFF' : palette.textPrimary },
              ]}
            >
              {isWatched ? 'Watching' : 'Watch'}
            </Text>
          </Pressable>
        </View>
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <View style={styles.snapHeaderRow}>
          <Text style={[styles.sectionTitle, { color: palette.textPrimary, marginBottom: 0 }]}>
            Market Data Snapshot
          </Text>
          {snap && !snap.is_synthetic && (
            <FreshnessBadge
              freshness={snap.data_freshness}
              delayMinutes={snap.delay_minutes}
              servedFromCache={snap.served_from_cache}
              cacheAgeSeconds={snap.cache_age_seconds}
              provider={snap.provider}
            />
          )}
        </View>
        {snap ? (
          <>
            {snap.is_synthetic && <SyntheticBanner label={snap.data_source_label} />}
            <Text style={[styles.snapMeta, { color: palette.textTertiary }]}>
              Session: {snap.market_session.replace(/_/g, ' ').toUpperCase()}
              {snapTimestamp ? ` • As of ${new Date(snapTimestamp).toLocaleString()}` : ''}
            </Text>
            <View style={styles.grid}>
              <Metric label="Last Price" value={snap.last_price !== null ? `$${snap.last_price.toFixed(2)}` : '—'} palette={palette} />
              <Metric label="Day Change" value={snap.day_change_pct !== null ? `${snap.day_change_pct >= 0 ? '+' : ''}${snap.day_change_pct.toFixed(2)}%` : '—'} palette={palette} />
              <Metric label="RVOL" value={snap.rvol !== null ? `${snap.rvol.toFixed(2)}x` : '—'} palette={palette} />
              <Metric label="Spread" value={snap.bid_ask_spread_pct !== null ? `${snap.bid_ask_spread_pct.toFixed(3)}%` : '—'} palette={palette} />
              <Metric label="VWAP" value={snap.vwap !== null ? `$${snap.vwap.toFixed(2)}` : '—'} palette={palette} />
              <Metric label="ATR-14" value={snap.atr_14 !== null ? `$${snap.atr_14.toFixed(2)}` : '—'} palette={palette} />
            </View>
          </>
        ) : (
          <Text style={[styles.emptyText, { color: palette.textSecondary }]}>
            Market snapshot not captured yet. Free Yahoo Finance / CNBC feeds populate automatically on the next catalyst event.
          </Text>
        )}
      </LiquidGlassSurface>

      <Text style={[styles.heading, { color: palette.textPrimary }]}>
        Recent Signals ({overview.signals.length})
      </Text>
      {overview.signals.length === 0 ? (
        <Text style={[styles.emptyText, { color: palette.textTertiary }]}>
          No signals recorded for ${sym}.
        </Text>
      ) : (
        overview.signals.map((sig) => (
          <SignalCard
            key={sig.id}
            signal={sig}
            onPress={() => router.push(`/signal/${sig.id}`)}
          />
        ))
      )}

      <Text style={[styles.heading, { color: palette.textPrimary }]}>
        Catalyst News ({overview.news.length})
      </Text>
      {overview.news.length === 0 ? (
        <Text style={[styles.emptyText, { color: palette.textTertiary }]}>
          No news articles linked to ${sym}.
        </Text>
      ) : (
        overview.news.map((art) => <NewsCard key={art.id} article={art} />)
      )}
    </ScrollView>
  );
}

function Metric({
  label,
  value,
  palette,
}: {
  label: string;
  value: string;
  palette: ReturnType<typeof useAppTheme>;
}) {
  return (
    <View style={styles.metricCell}>
      <Text style={[styles.metricLabel, { color: palette.textTertiary }]}>{label}</Text>
      <Text style={[styles.metricValue, { color: palette.textPrimary }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24 },
  card: { padding: 16, marginBottom: 14 },
  headerRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start' },
  titleCol: { flex: 1, marginRight: 10 },
  symbol: { fontSize: 26, fontWeight: '800' },
  company: { fontSize: 14, fontWeight: '600', marginTop: 2 },
  meta: { fontSize: 12, marginTop: 4 },
  watchBtn: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  watchBtnText: { fontSize: 12, fontWeight: '700' },
  snapHeaderRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
    marginBottom: 8,
  },
  snapMeta: { fontSize: 11, fontWeight: '500', marginBottom: 10 },
  sectionTitle: { fontSize: 16, fontWeight: '700', marginBottom: 10 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 12 },
  metricCell: { width: '50%' },
  metricLabel: { fontSize: 11, fontWeight: '600', marginBottom: 2 },
  metricValue: { fontSize: 15, fontWeight: '700', fontVariant: ['tabular-nums'] },
  heading: { fontSize: 16, fontWeight: '700', marginTop: 6, marginBottom: 10 },
  emptyText: { fontSize: 13, lineHeight: 19, marginBottom: 12 },
});
