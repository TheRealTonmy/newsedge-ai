import React, { useCallback, useMemo, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import * as Haptics from 'expo-haptics';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { NewsCard } from '@/components/cards/NewsCard';

type FreshnessFilter = 'ALL' | 'live' | 'delayed';
const FRESHNESS_CHIPS: Array<{ key: FreshnessFilter; label: string }> = [
  { key: 'ALL', label: 'ALL' },
  { key: 'live', label: 'LIVE WIRE' },
  { key: 'delayed', label: 'DELAYED RSS' },
];

export default function BreakingWireScreen() {
  const palette = useAppTheme();
  const [query, setQuery] = useState('');
  const [freshnessFilter, setFreshnessFilter] = useState<FreshnessFilter>('ALL');
  const [refreshing, setRefreshing] = useState(false);

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const news = useNewsEdgeStore((s) => s.news);
  const setNews = useNewsEdgeStore((s) => s.setNews);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return news.filter((item) => {
      if (!includeSynthetic && item.is_synthetic) return false;
      if (freshnessFilter !== 'ALL' && !item.is_synthetic) {
        const eff = item.news_freshness ?? (item.provider === 'financial_rss' ? 'delayed' : 'live');
        if (eff !== freshnessFilter) return false;
      }
      if (!q) return true;
      return (
        item.headline.toLowerCase().includes(q) ||
        item.source_name.toLowerCase().includes(q) ||
        item.tickers.some((t) => t.symbol.toLowerCase().includes(q))
      );
    });
  }, [news, query, includeSynthetic, freshnessFilter]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await apiClient.getNews(apiBaseUrl, { includeSynthetic });
      setNews(res.items);
    } catch {
      // Retain cached feed on error
    } finally {
      setRefreshing(false);
    }
  }, [apiBaseUrl, includeSynthetic, setNews]);

  return (
    <View style={[styles.container, { backgroundColor: palette.background }]}>
      <View style={styles.searchWrap}>
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="Search ticker, headline, or source..."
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
        <View style={styles.chipRow}>
          {FRESHNESS_CHIPS.map((chip) => {
            const active = freshnessFilter === chip.key;
            return (
              <Pressable
                key={chip.key}
                onPress={() => {
                  Haptics.selectionAsync().catch(() => undefined);
                  setFreshnessFilter(chip.key);
                }}
                style={[
                  styles.chip,
                  {
                    backgroundColor: active ? palette.accent : palette.surfaceOpaque,
                    borderColor: active ? palette.accent : palette.surfaceBorder,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.chipText,
                    { color: active ? '#FFFFFF' : palette.textSecondary },
                  ]}
                >
                  {chip.label}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      <FlatList
        data={filtered}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.list}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={onRefresh}
            tintColor={palette.accent}
          />
        }
        renderItem={({ item }) => <NewsCard article={item} />}
        ListEmptyComponent={
          <View
            style={[
              styles.empty,
              {
                backgroundColor: palette.surfaceOpaque,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.emptyTitle, { color: palette.textPrimary }]}>
              No Breaking Articles Yet
            </Text>
            <Text style={[styles.emptyBody, { color: palette.textSecondary }]}>
              Waiting for the next poll from free SEC EDGAR (8-K/6-K/S-3), Company IR
              wires, FDA releases, MarketWatch, CNBC, and Yahoo Finance RSS feeds.
            </Text>
          </View>
        }
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  searchWrap: {
    paddingHorizontal: 16,
    paddingTop: 8,
    paddingBottom: 12,
  },
  input: {
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 15,
  },
  chipRow: {
    flexDirection: 'row',
    gap: 8,
    marginTop: 10,
  },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  chipText: {
    fontSize: 11,
    fontWeight: '700',
    letterSpacing: 0.4,
  },
  list: {
    paddingHorizontal: 16,
    paddingBottom: 32,
  },
  empty: {
    marginTop: 20,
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
