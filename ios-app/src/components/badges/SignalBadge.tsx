import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { SignalType } from '@/types/api';
import { getSignalColors } from '@/theme/tokens';
import { useAppTheme } from '@/theme/useAppTheme';

interface SignalBadgeProps {
  type: SignalType;
  score?: number;
}

export function SignalBadge({ type, score }: SignalBadgeProps) {
  const palette = useAppTheme();
  const colors = getSignalColors(type, palette);

  return (
    <View
      accessibilityLabel={`${type} signal${score !== undefined ? `, score ${score.toFixed(0)} out of 100` : ''}`}
      style={[styles.badge, { backgroundColor: colors.bg, borderColor: colors.fg }]}
    >
      <Text style={[styles.label, { color: colors.fg }]}>{type}</Text>
      {score !== undefined && (
        <Text style={[styles.score, { color: colors.fg }]}>{Math.round(score)}</Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
    gap: 6,
  },
  label: {
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.6,
  },
  score: {
    fontSize: 12,
    fontWeight: '700',
    fontVariant: ['tabular-nums'],
  },
});
