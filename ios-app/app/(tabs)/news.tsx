import React, { useCallback, useMemo, useState } from 'react';
import {
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { NewsCard } from '@/components/cards/NewsCard';

export default function BreakingWireScreen() {
  const palette = useAppTheme();
  const [query, setQuery] = useState('');
  const [refreshing, setRefreshing] = useState(false);

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const news = useNewsEdgeStore((s) => s.news);
  const setNews = useNewsEdgeStore((s) => s.setNews);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return news.filter((item) => {
      if (!includeSynthetic && item.is_synthetic) return false;
      if (!q) return true;
      return (
        item.headline.toLowerCase().includes(q) ||
        item.source_name.toLowerCase().includes(q) ||
        item.tickers.some((t) => t.symbol.toLowerCase().includes(q))
      );
    });
  }, [news, query, includeSynthetic]);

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
              Connect Benzinga or Finnhub API credentials on the backend to populate the
              live deduplicated news wire, or trigger Synthetic Replay in System settings.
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
