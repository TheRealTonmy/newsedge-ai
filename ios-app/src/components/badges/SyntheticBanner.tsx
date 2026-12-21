import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useAppTheme } from '@/theme/useAppTheme';

interface SyntheticBannerProps {
  label?: string | null;
}

export function SyntheticBanner({ label }: SyntheticBannerProps) {
  const palette = useAppTheme();
  return (
    <View
      accessibilityRole="alert"
      style={[
        styles.banner,
        {
          backgroundColor: palette.syntheticBg,
          borderColor: palette.syntheticBorder,
        },
      ]}
    >
      <Text style={[styles.text, { color: palette.syntheticText }]}>
        {label || '[SYNTHETIC TEST DATA]'}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    alignSelf: 'flex-start',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
    borderWidth: StyleSheet.hairlineWidth,
    marginBottom: 8,
  },
  text: {
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 0.5,
  },
});
