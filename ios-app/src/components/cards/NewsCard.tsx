import React from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { NewsArticle } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';

interface NewsCardProps {
  article: NewsArticle;
}

function formatPublishedTimestamp(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  let relative: string;
  if (diffSec < 60) {
    relative = 'just now';
  } else if (diffSec < 3600) {
    relative = `${Math.floor(diffSec / 60)}m ago`;
  } else if (diffSec < 86400) {
    relative = `${Math.floor(diffSec / 3600)}h ago`;
  } else {
    relative = `${Math.floor(diffSec / 86400)}d ago`;
  }
  const hh = String(parsed.getUTCHours()).padStart(2, '0');
  const mm = String(parsed.getUTCMinutes()).padStart(2, '0');
  return `${relative} • ${hh}:${mm} UTC`;
}

function isOpenableSourceUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  const trimmed = url.trim();
  if (!/^https?:\/\//i.test(trimmed)) return false;
  if (trimmed.toLowerCase().includes('example.invalid')) return false;
  return true;
}

export function NewsCard({ article }: NewsCardProps) {
  const palette = useAppTheme();
  const router = useRouter();

  const freshness =
    article.news_freshness ??
    (article.is_synthetic
      ? 'synthetic'
      : article.provider === 'financial_rss'
        ? 'delayed'
        : 'live');

  const freshnessConfig =
    freshness === 'live'
      ? { label: 'LIVE WIRE', color: palette.buy, bg: palette.buyBg }
      : freshness === 'delayed'
        ? { label: 'DELAYED RSS', color: palette.watch, bg: palette.watchBg }
        : { label: 'SYNTHETIC', color: palette.syntheticText, bg: palette.syntheticBg };

  const publishedLabel = formatPublishedTimestamp(article.published_at);
  const canOpenUrl = isOpenableSourceUrl(article.url);

  return (
    <LiquidGlassSurface style={styles.card}>
      {article.is_synthetic && <SyntheticBanner label={article.data_source_label} />}

      <View style={styles.headerRow}>
        <View style={styles.sourceCol}>
          <Text style={[styles.source, { color: palette.accent }]} numberOfLines={1}>
            T{article.source_credibility_tier} • {article.source_name}
            {article.author ? ` • ${article.author}` : ''}
          </Text>
          {publishedLabel ? (
            <Text style={[styles.timestamp, { color: palette.textTertiary }]}>
              {publishedLabel}
            </Text>
          ) : null}
        </View>
        <View style={styles.headerRight}>
          <View
            style={[
              styles.freshBadge,
              { backgroundColor: freshnessConfig.bg, borderColor: freshnessConfig.color },
            ]}
          >
            <Text style={[styles.freshText, { color: freshnessConfig.color }]}>
              {freshnessConfig.label}
            </Text>
          </View>
          <Text style={[styles.novelty, { color: palette.textSecondary }]}>
            Novelty {Math.round(article.novelty_score * 100)}%
          </Text>
        </View>
      </View>

      <Text style={[styles.headline, { color: palette.textPrimary }]}>{article.headline}</Text>
      {article.teaser ? (
        <Text style={[styles.teaser, { color: palette.textSecondary }]} numberOfLines={2}>
          {article.teaser}
        </Text>
      ) : null}

      <View style={styles.chipRow}>
        {article.tickers.slice(0, 4).map((t) => (
          <Pressable
            key={t.symbol}
            onPress={() => router.push(`/ticker/${t.symbol}`)}
            accessibilityRole="button"
            accessibilityLabel={`Open ticker ${t.symbol}`}
            style={[
              styles.chip,
              {
                backgroundColor: palette.surfaceElevated,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.chipText, { color: palette.textPrimary }]}>${t.symbol}</Text>
          </Pressable>
        ))}
        {article.cluster_article_count > 1 && (
          <Text style={[styles.clusterMeta, { color: palette.textTertiary }]}>
            {article.cluster_article_count} sources clustered
          </Text>
        )}
        {article.is_recap && (
          <Text style={[styles.recapTag, { color: palette.watch }]}>RECAP</Text>
        )}
        {canOpenUrl && (
          <Pressable
            onPress={() => Linking.openURL(article.url!).catch(() => undefined)}
            accessibilityRole="link"
            accessibilityLabel="Open original news source"
            style={[
              styles.sourceBtn,
              {
                backgroundColor: palette.surfaceElevated,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.sourceBtnText, { color: palette.accent }]}>Source ↗</Text>
          </Pressable>
        )}
      </View>
    </LiquidGlassSurface>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 14,
    marginBottom: 10,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: 8,
    marginBottom: 6,
  },
  sourceCol: {
    flex: 1,
  },
  source: {
    fontSize: 11,
    fontWeight: '700',
    letterSpacing: 0.3,
  },
  timestamp: {
    fontSize: 10,
    fontWeight: '500',
    marginTop: 2,
    fontVariant: ['tabular-nums'],
  },
  headerRight: {
    alignItems: 'flex-end',
    gap: 3,
  },
  freshBadge: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 6,
    borderWidth: StyleSheet.hairlineWidth,
  },
  freshText: {
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.4,
  },
  novelty: {
    fontSize: 11,
    fontWeight: '600',
    fontVariant: ['tabular-nums'],
  },
  headline: {
    fontSize: 15,
    fontWeight: '600',
    lineHeight: 20,
    marginBottom: 5,
  },
  teaser: {
    fontSize: 13,
    lineHeight: 18,
    marginBottom: 8,
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 6,
    marginTop: 2,
  },
  chip: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 8,
    borderWidth: StyleSheet.hairlineWidth,
  },
  chipText: {
    fontSize: 11,
    fontWeight: '700',
  },
  clusterMeta: {
    fontSize: 11,
    fontWeight: '500',
    marginLeft: 4,
  },
  recapTag: {
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 0.5,
  },
  sourceBtn: {
    marginLeft: 'auto',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 8,
    borderWidth: StyleSheet.hairlineWidth,
  },
  sourceBtnText: {
    fontSize: 11,
    fontWeight: '700',
  },
});
