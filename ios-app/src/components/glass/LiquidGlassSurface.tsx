import React, { useEffect, useState } from 'react';
import {
  AccessibilityInfo,
  Platform,
  StyleProp,
  StyleSheet,
  View,
  ViewStyle,
} from 'react-native';
import {
  GlassView,
  isGlassEffectAPIAvailable,
  isLiquidGlassAvailable,
} from 'expo-glass-effect';
import { useAppTheme } from '@/theme/useAppTheme';

interface LiquidGlassSurfaceProps {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  glassEffectStyle?: 'regular' | 'clear' | 'none';
  isInteractive?: boolean;
  tintColor?: string;
  testID?: string;
}

/**
 * iOS 26.0+ Liquid Glass surface with strict accessibility fallback.
 *
 * - Verifies both isLiquidGlassAvailable() and isGlassEffectAPIAvailable().
 * - Listens to AccessibilityInfo.isReduceTransparencyEnabled() so users with
 *   Reduce Transparency receive an opaque high-contrast surface.
 * - Never applies opacity < 1 to GlassView per Apple & Expo iOS 26 guidance.
 */
export function LiquidGlassSurface({
  children,
  style,
  glassEffectStyle = 'regular',
  isInteractive = false,
  tintColor,
  testID,
}: LiquidGlassSurfaceProps) {
  const palette = useAppTheme();
  const [reduceTransparency, setReduceTransparency] = useState(false);

  useEffect(() => {
    let mounted = true;
    AccessibilityInfo.isReduceTransparencyEnabled()
      .then((enabled) => {
        if (mounted) setReduceTransparency(Boolean(enabled));
      })
      .catch(() => {
        // Default to safe state
      });

    const subscription = AccessibilityInfo.addEventListener(
      'reduceTransparencyChanged',
      (enabled) => {
        setReduceTransparency(Boolean(enabled));
      }
    );
    return () => {
      mounted = false;
      subscription?.remove?.();
    };
  }, []);

  const canRenderNativeGlass =
    Platform.OS === 'ios' &&
    !reduceTransparency &&
    glassEffectStyle !== 'none' &&
    isLiquidGlassAvailable() &&
    isGlassEffectAPIAvailable();

  if (canRenderNativeGlass) {
    return (
      <GlassView
        testID={testID ?? 'liquid-glass-surface'}
        glassEffectStyle={glassEffectStyle}
        colorScheme={palette.mode}
        isInteractive={isInteractive}
        tintColor={tintColor}
        style={[
          styles.base,
          {
            borderColor: palette.surfaceBorder,
          },
          style,
        ]}
      >
        {children}
      </GlassView>
    );
  }

  return (
    <View
      testID={testID ?? 'liquid-glass-fallback'}
      style={[
        styles.base,
        {
          backgroundColor: palette.surfaceOpaque,
          borderColor: palette.surfaceBorder,
        },
        style,
      ]}
    >
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderRadius: 18,
    borderWidth: StyleSheet.hairlineWidth,
    overflow: 'hidden',
  },
});
