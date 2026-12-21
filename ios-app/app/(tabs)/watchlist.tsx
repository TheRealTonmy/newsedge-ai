import React, { useCallback, useEffect, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useRouter } from 'expo-router';
import * as Haptics from 'expo-haptics';
import { TickerItem } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';

export default function WatchlistScreen() {
  const palette = useAppTheme();
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [viewMode, setViewMode] = useState<'all' | 'watchlist'>('all');
  const [tickers, setTickers] = useState<TickerItem[]>([]);
  const [refreshing, setRefreshing] = useState(false);

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const deviceId = useNewsEdgeStore((s) => s.deviceId);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const watchlist = useNewsEdgeStore((s) => s.watchlist);
  const setWatchlist = useNewsEdgeStore((s) => s.setWatchlist);

  const watchedSymbols = new Set(watchlist.map((w) => w.symbol));

  const displayedTickers =
    viewMode === 'watchlist'
      ? tickers.filter((t) => watchedSymbols.has(t.symbol))
      : tickers;

  const loadData = useCallback(async () => {
    setRefreshing(true);
    try {
      const [tRes, wRes] = await Promise.all([
        apiClient.getTickers(apiBaseUrl, { q: query || undefined, includeSynthetic }),
        apiClient.getWatchlist(apiBaseUrl, deviceId),
      ]);
      setTickers(tRes);
      setWatchlist(wRes);
    } catch {
      // Keep current list on failure
    } finally {
      setRefreshing(false);
    }
  }, [apiBaseUrl, deviceId, includeSynthetic, query, setWatchlist]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const toggleWatch = async (symbol: string) => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => undefined);
    try {
      if (watchedSymbols.has(symbol)) {
        await apiClient.removeFromWatchlist(apiBaseUrl, deviceId, symbol);
      } else {
        await apiClient.addToWatchlist(apiBaseUrl, deviceId, symbol);
      }
      const updated = await apiClient.getWatchlist(apiBaseUrl, deviceId);
      setWatchlist(updated);
    } catch {
      // Ignore transient network failure
    }
  };

  return (
    <View style={[styles.container, { backgroundColor: palette.background }]}>
      <View style={styles.searchWrap}>
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="Search US tickers (e.g. NVDA, AAPL, LLY)..."
          placeholderTextColor={palette.textTertiary}
          autoCapitalize="characters"
          clearButtonMode="while-editing"
          style={[
            styles.input,
            {
              backgroundColor: palette.surfaceOpaque,
              borderColor: palette.surfaceBorder,
              color: palette.textPrimary,
            },
          ]}
        />
        <View style={styles.segRow}>
          <Pressable
            onPress={() => {
              Haptics.selectionAsync().catch(() => undefined);
              setViewMode('all');
            }}
            style={[
              styles.segBtn,
              {
                backgroundColor: viewMode === 'all' ? palette.accent : palette.surfaceOpaque,
                borderColor: viewMode === 'all' ? palette.accent : palette.surfaceBorder,
              },
            ]}
          >
            <Text
              style={[
                styles.segText,
                { color: viewMode === 'all' ? '#FFFFFF' : palette.textSecondary },
              ]}
            >
              All US Tickers
            </Text>
          </Pressable>
          <Pressable
            onPress={() => {
              Haptics.selectionAsync().catch(() => undefined);
              setViewMode('watchlist');
            }}
            style={[
              styles.segBtn,
              {
                backgroundColor: viewMode === 'watchlist' ? palette.accent : palette.surfaceOpaque,
                borderColor: viewMode === 'watchlist' ? palette.accent : palette.surfaceBorder,
              },
            ]}
          >
            <Text
              style={[
                styles.segText,
                { color: viewMode === 'watchlist' ? '#FFFFFF' : palette.textSecondary },
              ]}
            >
              My Watchlist ({watchlist.length})
            </Text>
          </Pressable>
        </View>
      </View>

      <FlatList
        data={displayedTickers}
        keyExtractor={(item) => item.symbol}
        contentContainerStyle={styles.list}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={loadData}
            tintColor={palette.accent}
          />
        }
        renderItem={({ item }) => {
          const isWatched = watchedSymbols.has(item.symbol);
          return (
            <LiquidGlassSurface style={styles.row}>
              <Pressable
                style={styles.info}
                onPress={() => router.push(`/ticker/${item.symbol}`)}
              >
                <View style={styles.symLine}>
                  <Text style={[styles.symbol, { color: palette.textPrimary }]}>
                    ${item.symbol}
                  </Text>
                  <Text style={[styles.exchange, { color: palette.textTertiary }]}>
                    {item.exchange}
                  </Text>
                  {item.signal_count > 0 && (
                    <Text style={[styles.sigCount, { color: palette.accent }]}>
                      {item.signal_count} sig
                    </Text>
                  )}
                </View>
                <Text
                  style={[styles.company, { color: palette.textSecondary }]}
                  numberOfLines={1}
                >
                  {item.company_name}
                </Text>
              </Pressable>

              <Pressable
                onPress={() => toggleWatch(item.symbol)}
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
            </LiquidGlassSurface>
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  searchWrap: {
    paddingHorizontal: 16,
    paddingTop: 8,
    paddingBottom: 8,
  },
  input: {
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 15,
  },
  subText: {
    fontSize: 12,
    fontWeight: '600',
    marginTop: 8,
  },
  segRow: {
    flexDirection: 'row',
    gap: 8,
    marginTop: 10,
  },
  segBtn: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 8,
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
  },
  segText: {
    fontSize: 12,
    fontWeight: '700',
  },
  list: {
    paddingHorizontal: 16,
    paddingBottom: 32,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    padding: 13,
    marginBottom: 9,
  },
  info: {
    flex: 1,
    marginRight: 10,
  },
  symLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  symbol: {
    fontSize: 16,
    fontWeight: '800',
  },
  exchange: {
    fontSize: 11,
    fontWeight: '600',
  },
  sigCount: {
    fontSize: 11,
    fontWeight: '700',
  },
  company: {
    fontSize: 12,
    marginTop: 2,
  },
  watchBtn: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  watchBtnText: {
    fontSize: 12,
    fontWeight: '700',
  },
});
