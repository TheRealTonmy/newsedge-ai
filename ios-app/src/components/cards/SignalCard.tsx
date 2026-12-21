import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import * as Haptics from 'expo-haptics';
import { TradingSignal } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';
import { SignalBadge } from '@/components/badges/SignalBadge';
import { SyntheticBanner } from '@/components/badges/SyntheticBanner';
import { FreshnessBadge } from '@/components/badges/FreshnessBadge';

interface SignalCardProps {
  signal: TradingSignal;
  onPress: () => void;
}

export function SignalCard({ signal, onPress }: SignalCardProps) {
  const palette = useAppTheme();

  const handlePress = () => {
    Haptics.selectionAsync().catch(() => undefined);
    onPress();
  };

  const pct = signal.day_change_pct;
  const pctColor =
    pct === null || pct === undefined
      ? palette.textTertiary
      : pct >= 0
      ? palette.buy
      : palette.bearish;

  return (
    <Pressable onPress={handlePress} style={styles.wrapper} accessibilityRole="button">
      <LiquidGlassSurface style={styles.card} isInteractive>
        {signal.is_synthetic && <SyntheticBanner label={signal.data_source_label} />}

        <View style={styles.topRow}>
          <View style={styles.tickerGroup}>
            <Text style={[styles.symbol, { color: palette.textPrimary }]}>${signal.symbol}</Text>
            <Text style={[styles.catalyst, { color: palette.textTertiary }]} numberOfLines={1}>
              {signal.catalyst_type.replace(/_/g, ' ')}
              {signal.risk_level ? ` • ${signal.risk_level} RISK` : ''}
              {signal.time_horizon ? ` • ${signal.time_horizon.replace(/_/g, ' ')}` : ''}
            </Text>
          </View>
          <SignalBadge type={signal.signal_type} score={signal.composite_score} />
        </View>

        <Text style={[styles.headline, { color: palette.textPrimary }]} numberOfLines={2}>
          {signal.headline}
        </Text>

        <View style={styles.metricsRow}>
          <MetricCell
            label="PRICE"
            value={signal.last_price !== null ? `$${signal.last_price.toFixed(2)}` : '—'}
            color={palette.textPrimary}
            subColor={palette.textTertiary}
          />
          <MetricCell
            label="DAY %"
            value={pct !== null && pct !== undefined ? `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%` : '—'}
            color={pctColor}
            subColor={palette.textTertiary}
          />
          <MetricCell
            label="RVOL"
            value={signal.rvol !== null ? `${signal.rvol.toFixed(2)}x` : '—'}
            color={signal.rvol !== null && signal.rvol >= 1.5 ? palette.buy : palette.textSecondary}
            subColor={palette.textTertiary}
          />
          <MetricCell
            label="GATES"
            value={`${Object.values(signal.gate_audit).filter((g) => g.passed).length}/6`}
            color={signal.gate_passed_all ? palette.buy : palette.watch}
            subColor={palette.textTertiary}
          />
        </View>

        <Text style={[styles.reason, { color: palette.textSecondary }]} numberOfLines={2}>
          {signal.primary_reason}
        </Text>

        <View style={[styles.footerRow, { borderTopColor: palette.divider }]}>
          <Text style={[styles.source, { color: palette.textTertiary }]}>
            {signal.source_name}
          </Text>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <FreshnessBadge
              freshness={signal.data_freshness}
              delayMinutes={signal.delay_minutes}
              servedFromCache={signal.served_from_cache}
              cacheAgeSeconds={signal.cache_age_seconds}
            />
            <Text style={[styles.advisory, { color: palette.textTertiary }]}>
              Advisory Only
            </Text>
          </View>
        </View>
      </LiquidGlassSurface>
    </Pressable>
  );
}

function MetricCell({
  label,
  value,
  color,
  subColor,
}: {
  label: string;
  value: string;
  color: string;
  subColor: string;
}) {
  return (
    <View style={styles.metricCell}>
      <Text style={[styles.metricLabel, { color: subColor }]}>{label}</Text>
      <Text style={[styles.metricValue, { color }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: {
    marginBottom: 12,
  },
  card: {
    padding: 15,
  },
  topRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 8,
  },
  tickerGroup: {
    flex: 1,
    marginRight: 10,
  },
  symbol: {
    fontSize: 20,
    fontWeight: '800',
    letterSpacing: -0.3,
    fontVariant: ['tabular-nums'],
  },
  catalyst: {
    fontSize: 11,
    fontWeight: '600',
    letterSpacing: 0.4,
    marginTop: 1,
  },
  headline: {
    fontSize: 15,
    fontWeight: '600',
    lineHeight: 20,
    marginBottom: 12,
  },
  metricsRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: 10,
  },
  metricCell: {
    minWidth: 64,
  },
  metricLabel: {
    fontSize: 10,
    fontWeight: '700',
    letterSpacing: 0.4,
    marginBottom: 2,
  },
  metricValue: {
    fontSize: 14,
    fontWeight: '700',
    fontVariant: ['tabular-nums'],
  },
  reason: {
    fontSize: 13,
    lineHeight: 18,
    marginBottom: 10,
  },
  footerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingTop: 8,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  source: {
    fontSize: 11,
    fontWeight: '500',
  },
  advisory: {
    fontSize: 11,
    fontWeight: '600',
  },
});
