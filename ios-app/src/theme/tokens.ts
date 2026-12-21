import { SignalType } from '@/types/api';

export interface AppPalette {
  mode: 'light' | 'dark';
  background: string;
  backgroundSecondary: string;
  surfaceOpaque: string;
  surfaceElevated: string;
  surfaceBorder: string;
  textPrimary: string;
  textSecondary: string;
  textTertiary: string;
  accent: string;
  buy: string;
  buyBg: string;
  watch: string;
  watchBg: string;
  avoid: string;
  avoidBg: string;
  bearish: string;
  bearishBg: string;
  syntheticBg: string;
  syntheticText: string;
  syntheticBorder: string;
  divider: string;
}

export const LIGHT_PALETTE: AppPalette = {
  mode: 'light',
  background: '#F2F2F7',
  backgroundSecondary: '#E5E5EA',
  surfaceOpaque: '#FFFFFF',
  surfaceElevated: '#F9F9FB',
  surfaceBorder: 'rgba(60, 60, 67, 0.14)',
  textPrimary: '#0B0B0F',
  textSecondary: '#3C3C43',
  textTertiary: '#636366',
  accent: '#007AFF',
  buy: '#0B7A3E',
  buyBg: 'rgba(11, 122, 62, 0.12)',
  watch: '#B25E00',
  watchBg: 'rgba(255, 149, 0, 0.16)',
  avoid: '#48484A',
  avoidBg: 'rgba(118, 118, 128, 0.16)',
  bearish: '#C41E3A',
  bearishBg: 'rgba(255, 59, 48, 0.13)',
  syntheticBg: 'rgba(255, 204, 0, 0.22)',
  syntheticText: '#664D00',
  syntheticBorder: 'rgba(204, 153, 0, 0.55)',
  divider: 'rgba(60, 60, 67, 0.12)',
};

export const DARK_PALETTE: AppPalette = {
  mode: 'dark',
  background: '#050608',
  backgroundSecondary: '#0E1117',
  surfaceOpaque: '#141820',
  surfaceElevated: '#1C222D',
  surfaceBorder: 'rgba(255, 255, 255, 0.13)',
  textPrimary: '#F5F7FA',
  textSecondary: '#B8C0CC',
  textTertiary: '#8A94A6',
  accent: '#0A84FF',
  buy: '#30D158',
  buyBg: 'rgba(48, 209, 88, 0.16)',
  watch: '#FFD60A',
  watchBg: 'rgba(255, 214, 10, 0.15)',
  avoid: '#98989D',
  avoidBg: 'rgba(152, 152, 157, 0.18)',
  bearish: '#FF453A',
  bearishBg: 'rgba(255, 69, 58, 0.16)',
  syntheticBg: 'rgba(255, 214, 10, 0.16)',
  syntheticText: '#FFE066',
  syntheticBorder: 'rgba(255, 214, 10, 0.45)',
  divider: 'rgba(255, 255, 255, 0.09)',
};

export function getSignalColors(type: SignalType, palette: AppPalette) {
  switch (type) {
    case 'BUY':
      return { fg: palette.buy, bg: palette.buyBg };
    case 'WATCH':
      return { fg: palette.watch, bg: palette.watchBg };
    case 'BEARISH':
      return { fg: palette.bearish, bg: palette.bearishBg };
    case 'AVOID':
    default:
      return { fg: palette.avoid, bg: palette.avoidBg };
  }
}
