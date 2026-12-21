import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme/useAppTheme';

interface FreshnessBadgeProps {
  freshness?: string | null;
  delayMinutes?: number;
  servedFromCache?: boolean;
  cacheAgeSeconds?: number;
  provider?: string | null;
}

/** Clearly distinguishes REAL-TIME, DELAYED, CACHED, and UNAVAILABLE market data. */
export function FreshnessBadge({
  freshness,
  delayMinutes = 0,
  servedFromCache = false,
  cacheAgeSeconds = 0,
  provider,
}: FreshnessBadgeProps) {
  const palette = useAppTheme();

  if (!freshness || freshness === 'synthetic') return null;

  let label = 'UNAVAILABLE';
  let color = palette.textTertiary;
  let bg = palette.avoidBg;

  if (servedFromCache || freshness === 'cached') {
    label = `CACHED ${cacheAgeSeconds}s`;
    color = palette.accent;
    bg = palette.surfaceElevated;
  } else if (freshness === 'delayed' || delayMinutes > 0) {
    label = delayMinutes > 0 ? `DELAYED ${delayMinutes}m` : 'DELAYED';
    color = palette.watch;
    bg = palette.watchBg;
  } else if (freshness === 'real_time') {
    label = 'REAL-TIME';
    color = palette.buy;
    bg = palette.buyBg;
  }

  const providerTag = provider ? ` • ${provider.replace(/_/g, ' ').toUpperCase()}` : '';

  return (
    <View style={[styles.badge, { backgroundColor: bg, borderColor: color }]}>
      <Text style={[styles.text, { color }]}>
        {label}
        {providerTag}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    alignSelf: 'flex-start',
    paddingHorizontal: 7,
    paddingVertical: 2,
    borderRadius: 6,
    borderWidth: StyleSheet.hairlineWidth,
  },
  text: {
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.4,
    fontVariant: ['tabular-nums'],
  },
});
