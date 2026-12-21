import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme/useAppTheme';

interface StatusPillProps {
  label: string;
  ok: boolean;
  muted?: boolean;
}

export function StatusPill({ label, ok, muted = false }: StatusPillProps) {
  const palette = useAppTheme();
  const dotColor = muted ? palette.avoid : ok ? palette.buy : palette.bearish;
  return (
    <View
      style={[
        styles.pill,
        {
          backgroundColor: palette.surfaceElevated,
          borderColor: palette.surfaceBorder,
        },
      ]}
    >
      <View style={[styles.dot, { backgroundColor: dotColor }]} />
      <Text style={[styles.text, { color: palette.textSecondary }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  pill: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
    gap: 6,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
  },
  text: {
    fontSize: 11,
    fontWeight: '600',
    fontVariant: ['tabular-nums'],
  },
});
