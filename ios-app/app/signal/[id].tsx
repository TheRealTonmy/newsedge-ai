import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { TradingSignal } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SignalBadge } from '@/components/badges/SignalBadge';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';
import { FreshnessBadge } from '@/components/badges/FreshnessBadge';
import { GateAuditPanel } from '@/components/audit/GateAuditPanel';

export default function SignalDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const palette = useAppTheme();

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const cached = useNewsEdgeStore((s) => s.signals.find((item) => item.id === id));
  const [signal, setSignal] = useState<TradingSignal | null>(cached ?? null);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    if (cached) {
      setSignal(cached);
      setLoading(false);
      return;
    }
    setLoading(true);
    apiClient
      .getSignalById(apiBaseUrl, id)
      .then((res) => setSignal(res))
      .catch((err) => setError(err instanceof Error ? err.message : 'Signal not found.'))
      .finally(() => setLoading(false));
  }, [apiBaseUrl, cached, id]);

  if (loading) {
    return (
      <View style={[styles.center, { backgroundColor: palette.background }]}>
        <ActivityIndicator color={palette.accent} />
      </View>
    );
  }

  if (!signal || error) {
    return (
      <View style={[styles.center, { backgroundColor: palette.background }]}>
        <Text style={[styles.errText, { color: palette.textSecondary }]}>
          {error || 'Signal unavailable.'}
        </Text>
      </View>
    );
  }

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
    >
      <LiquidGlassSurface style={styles.card}>
        {signal.is_synthetic && <SyntheticBanner label={signal.data_source_label} />}
        <View style={styles.headerRow}>
          <Pressable onPress={() => router.push(`/ticker/${signal.symbol}`)}>
            <Text style={[styles.symbol, { color: palette.accent }]}>${signal.symbol}</Text>
            {signal.company_name && (
              <Text style={[styles.company, { color: palette.textTertiary }]}>
                {signal.company_name}
              </Text>
            )}
          </Pressable>
          <SignalBadge type={signal.signal_type} score={signal.composite_score} />
        </View>
        <Text style={[styles.headline, { color: palette.textPrimary }]}>{signal.headline}</Text>
        <Text style={[styles.reason, { color: palette.textSecondary }]}>
          {signal.primary_reason}
        </Text>
        <View style={styles.flagRow}>
          <MetaChip label="Risk" value={signal.risk_level || 'MODERATE'} palette={palette} />
          <MetaChip
            label="Horizon"
            value={(signal.time_horizon || 'SWING_1_5D').replace(/_/g, ' ')}
            palette={palette}
          />
          {signal.priced_in_assessment ? (
            <MetaChip
              label="Priced-In"
              value={signal.priced_in_assessment.replace(/_/g, ' ')}
              palette={palette}
            />
          ) : null}
        </View>
      </LiquidGlassSurface>

      <GateAuditPanel gateAudit={signal.gate_audit} />

      <LiquidGlassSurface style={styles.card}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <Text style={[styles.sectionTitle, { color: palette.textPrimary, marginBottom: 0 }]}>
            Market Tape Snapshot ({signal.market_data_provider || 'n/a'})
          </Text>
          <FreshnessBadge
            freshness={signal.data_freshness}
            delayMinutes={signal.delay_minutes}
            servedFromCache={signal.served_from_cache}
            cacheAgeSeconds={signal.cache_age_seconds}
          />
        </View>
        <View style={styles.grid}>
          <SnapshotCell label="Last Price" value={signal.last_price !== null ? `$${signal.last_price.toFixed(2)}` : '—'} palette={palette} />
          <SnapshotCell label="Day Change" value={signal.day_change_pct !== null ? `${signal.day_change_pct >= 0 ? '+' : ''}${signal.day_change_pct.toFixed(2)}%` : '—'} palette={palette} />
          <SnapshotCell label="Pre-News Price" value={signal.pre_news_price != null ? `$${signal.pre_news_price.toFixed(2)}` : '—'} palette={palette} />
          <SnapshotCell label="Post-News Δ" value={signal.post_news_price_change_pct != null ? `${signal.post_news_price_change_pct >= 0 ? '+' : ''}${signal.post_news_price_change_pct.toFixed(2)}%` : '—'} palette={palette} />
          <SnapshotCell label="5m Move" value={signal.price_move_5m_pct !== null ? `${signal.price_move_5m_pct >= 0 ? '+' : ''}${signal.price_move_5m_pct.toFixed(2)}%` : '—'} palette={palette} />
          <SnapshotCell label="30m Move" value={signal.price_move_30m_pct !== null ? `${signal.price_move_30m_pct >= 0 ? '+' : ''}${signal.price_move_30m_pct.toFixed(2)}%` : '—'} palette={palette} />
          <SnapshotCell label="RVOL" value={signal.rvol !== null ? `${signal.rvol.toFixed(2)}x` : '—'} palette={palette} />
          <SnapshotCell label="Post/Pre 5m Vol" value={signal.post_news_volume_ratio != null ? `${signal.post_news_volume_ratio.toFixed(2)}x` : '—'} palette={palette} />
          <SnapshotCell label="Spread" value={signal.bid_ask_spread_pct !== null ? `${signal.bid_ask_spread_pct.toFixed(3)}%` : '—'} palette={palette} />
          <SnapshotCell label="20d $Vol" value={signal.avg_daily_dollar_volume_20d !== null ? `$${(signal.avg_daily_dollar_volume_20d / 1_000_000).toFixed(1)}M` : '—'} palette={palette} />
          <SnapshotCell label="Session" value={signal.market_session ? signal.market_session.replace('_', ' ').toUpperCase() : '—'} palette={palette} />
        </View>
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.sectionTitle, { color: palette.textPrimary }]}>
          AI Catalyst Analysis ({signal.ai_provider_model || 'gemini'})
        </Text>
        <Text style={[styles.body, { color: palette.textSecondary }]}>
          {signal.reasoning_summary}
        </Text>

        {signal.key_facts.length > 0 && (
          <>
            <Text style={[styles.subTitle, { color: palette.textPrimary }]}>Evidence & Key Facts</Text>
            {signal.key_facts.map((fact, idx) => (
              <Text key={idx} style={[styles.bullet, { color: palette.textSecondary }]}>
                • {fact}
              </Text>
            ))}
          </>
        )}

        {(signal.bullish_arguments?.length ?? 0) > 0 && (
          <>
            <Text style={[styles.subTitle, { color: palette.buy }]}>Bullish Arguments</Text>
            {signal.bullish_arguments!.map((arg, idx) => (
              <Text key={idx} style={[styles.bullet, { color: palette.textSecondary }]}>
                • {arg}
              </Text>
            ))}
          </>
        )}

        {(signal.bearish_arguments?.length ?? 0) > 0 && (
          <>
            <Text style={[styles.subTitle, { color: palette.bearish }]}>Bearish Arguments</Text>
            {signal.bearish_arguments!.map((arg, idx) => (
              <Text key={idx} style={[styles.bullet, { color: palette.textSecondary }]}>
                • {arg}
              </Text>
            ))}
          </>
        )}

        {(signal.invalidation_conditions?.length ?? 0) > 0 && (
          <>
            <Text style={[styles.subTitle, { color: palette.watch }]}>Invalidation Conditions</Text>
            {signal.invalidation_conditions!.map((cond, idx) => (
              <Text key={idx} style={[styles.bullet, { color: palette.textSecondary }]}>
                • {cond}
              </Text>
            ))}
          </>
        )}

        {signal.risk_factors.length > 0 && (
          <>
            <Text style={[styles.subTitle, { color: palette.bearish }]}>Risk Factors</Text>
            {signal.risk_factors.map((risk, idx) => (
              <Text key={idx} style={[styles.bullet, { color: palette.textSecondary }]}>
                • {risk}
              </Text>
            ))}
          </>
        )}

        <View style={styles.flagRow}>
          <RiskFlag label="Dilution" active={signal.has_dilution_risk} palette={palette} />
          <RiskFlag label="Regulatory" active={signal.has_regulatory_risk} palette={palette} />
          <RiskFlag label="Going Concern" active={signal.has_going_concern_risk} palette={palette} />
        </View>

        {signal.source_url && !signal.is_synthetic ? (
          <Pressable
            onPress={() => Linking.openURL(signal.source_url!).catch(() => undefined)}
            style={[styles.sourceBtn, { borderColor: palette.accent }]}
          >
            <Text style={[styles.sourceBtnText, { color: palette.accent }]}>
              Open Original Source ({signal.source_name})
            </Text>
          </Pressable>
        ) : null}
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.disclaimerCard}>
        <Text style={[styles.disclaimerTitle, { color: palette.textPrimary }]}>
          Scoring Methodology & Advisory-Only Disclaimer
        </Text>
        {signal.scoring_methodology ? (
          <Text style={[styles.disclaimerText, { color: palette.textSecondary, marginBottom: 6 }]}>
            {signal.scoring_methodology}
          </Text>
        ) : null}
        <Text style={[styles.disclaimerText, { color: palette.textTertiary }]}>
          NEWSEDGE AI provides research and educational market intelligence only. It never
          executes trades and does not constitute personalized investment advice.
        </Text>
      </LiquidGlassSurface>
    </ScrollView>
  );
}

function MetaChip({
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
        styles.riskFlag,
        {
          backgroundColor: palette.surfaceElevated,
          borderColor: palette.surfaceBorder,
        },
      ]}
    >
      <Text style={[styles.riskFlagText, { color: palette.textPrimary }]}>
        {label}: {value}
      </Text>
    </View>
  );
}

function SnapshotCell({
  label,
  value,
  palette,
}: {
  label: string;
  value: string;
  palette: ReturnType<typeof useAppTheme>;
}) {
  return (
    <View style={styles.cell}>
      <Text style={[styles.cellLabel, { color: palette.textTertiary }]}>{label}</Text>
      <Text style={[styles.cellValue, { color: palette.textPrimary }]}>{value}</Text>
    </View>
  );
}

function RiskFlag({
  label,
  active,
  palette,
}: {
  label: string;
  active: boolean;
  palette: ReturnType<typeof useAppTheme>;
}) {
  return (
    <View
      style={[
        styles.riskFlag,
        {
          backgroundColor: active ? palette.bearishBg : palette.surfaceElevated,
          borderColor: active ? palette.bearish : palette.surfaceBorder,
        },
      ]}
    >
      <Text
        style={[
          styles.riskFlagText,
          { color: active ? palette.bearish : palette.textTertiary },
        ]}
      >
        {label}: {active ? 'YES' : 'NO'}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24 },
  errText: { fontSize: 14 },
  card: { padding: 16, marginBottom: 14 },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 10,
  },
  symbol: { fontSize: 24, fontWeight: '800' },
  company: { fontSize: 12, marginTop: 2 },
  headline: { fontSize: 17, fontWeight: '700', lineHeight: 23, marginBottom: 8 },
  reason: { fontSize: 13, lineHeight: 19 },
  sectionTitle: { fontSize: 16, fontWeight: '700', marginBottom: 12 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 12 },
  cell: { width: '50%' },
  cellLabel: { fontSize: 11, fontWeight: '600', marginBottom: 2 },
  cellValue: { fontSize: 15, fontWeight: '700', fontVariant: ['tabular-nums'] },
  body: { fontSize: 13, lineHeight: 19, marginBottom: 12 },
  subTitle: { fontSize: 13, fontWeight: '700', marginTop: 6, marginBottom: 4 },
  bullet: { fontSize: 13, lineHeight: 19, marginBottom: 3 },
  flagRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  riskFlag: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 8,
    borderWidth: StyleSheet.hairlineWidth,
  },
  riskFlagText: { fontSize: 11, fontWeight: '700' },
  sourceBtn: {
    marginTop: 14,
    paddingVertical: 10,
    borderRadius: 10,
    borderWidth: 1,
    alignItems: 'center',
  },
  sourceBtnText: { fontSize: 13, fontWeight: '700' },
  disclaimerCard: { padding: 14, marginBottom: 16 },
  disclaimerTitle: { fontSize: 12, fontWeight: '700', marginBottom: 4 },
  disclaimerText: { fontSize: 11, lineHeight: 16 },
});
