import React from 'react';
import { AccessibilityInfo, Platform, Text } from 'react-native';
import { render, waitFor } from '@testing-library/react-native';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';

describe('LiquidGlassSurface', () => {
  const originalOS = Platform.OS;

  beforeEach(() => {
    Object.defineProperty(Platform, 'OS', { value: 'ios', configurable: true });
    jest.clearAllMocks();
  });

  afterAll(() => {
    Object.defineProperty(Platform, 'OS', { value: originalOS, configurable: true });
  });

  it('renders native GlassView on iOS when Reduce Transparency is disabled', async () => {
    jest.spyOn(AccessibilityInfo, 'isReduceTransparencyEnabled').mockResolvedValue(false);
    const { findByTestId, getByText } = await render(
      <LiquidGlassSurface>
        <Text>Glass Content</Text>
      </LiquidGlassSurface>
    );
    const surface = await findByTestId('liquid-glass-surface');
    expect(surface).toBeTruthy();
    expect(getByText('Glass Content')).toBeTruthy();
  });

  it('falls back to opaque accessible surface when Reduce Transparency is enabled', async () => {
    jest.spyOn(AccessibilityInfo, 'isReduceTransparencyEnabled').mockResolvedValue(true);
    const { findByTestId } = await render(
      <LiquidGlassSurface>
        <Text>Accessible Content</Text>
      </LiquidGlassSurface>
    );
    await waitFor(async () => {
      const fallback = await findByTestId('liquid-glass-fallback');
      expect(fallback).toBeTruthy();
    });
  });
});
