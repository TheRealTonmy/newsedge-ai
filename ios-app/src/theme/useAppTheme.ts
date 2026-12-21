import { useColorScheme } from 'react-native';
import { AppPalette, DARK_PALETTE, LIGHT_PALETTE } from '@/theme/tokens';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';

export function useAppTheme(): AppPalette {
  const systemScheme = useColorScheme();
  const themeOverride = useNewsEdgeStore((s) => s.themeOverride);
  const resolved = themeOverride === 'system' ? systemScheme || 'dark' : themeOverride;
  return resolved === 'light' ? LIGHT_PALETTE : DARK_PALETTE;
}
