import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { NewsArticle } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';

interface NewsCardProps {
  article: NewsArticle;
}

export function NewsCard({ article }: NewsCardProps) {
  const palette = useAppTheme();
  return (
    <LiquidGlassSurface style={styles.card}>
      {article.is_synthetic && <SyntheticBanner label={article.data_source_label} />}

      <View style={styles.headerRow}>
        <Text style={[styles.source, { color: palette.accent }]}>
          T{article.source_credibility_tier} • {article.source_name}
        </Text>
        <Text style={[styles.novelty, { color: palette.textSecondary }]}>
          Novelty {Math.round(article.novelty_score * 100)}%
        </Text>
      </View>

      <Text style={[styles.headline, { color: palette.textPrimary }]}>{article.headline}</Text>
      {article.teaser ? (
        <Text style={[styles.teaser, { color: palette.textSecondary }]} numberOfLines={2}>
          {article.teaser}
        </Text>
      ) : null}

      <View style={styles.chipRow}>
        {article.tickers.slice(0, 4).map((t) => (
          <View
            key={t.symbol}
            style={[
              styles.chip,
              {
                backgroundColor: palette.surfaceElevated,
                borderColor: palette.surfaceBorder,
              },
            ]}
          >
            <Text style={[styles.chipText, { color: palette.textPrimary }]}>${t.symbol}</Text>
          </View>
        ))}
        {article.cluster_article_count > 1 && (
          <Text style={[styles.clusterMeta, { color: palette.textTertiary }]}>
            {article.cluster_article_count} sources clustered
          </Text>
        )}
        {article.is_recap && (
          <Text style={[styles.recapTag, { color: palette.watch }]}>RECAP</Text>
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
    marginBottom: 6,
  },
  source: {
    fontSize: 11,
    fontWeight: '700',
    letterSpacing: 0.3,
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
    marginLeft: 'auto',
  },
});
