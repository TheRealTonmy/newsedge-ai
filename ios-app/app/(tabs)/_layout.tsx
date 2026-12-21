import React from 'react';
import { Tabs } from 'expo-router';
import { SymbolView } from 'expo-symbols';
import * as Haptics from 'expo-haptics';
import { useAppTheme } from '@/theme/useAppTheme';

export default function TabsLayout() {
  const palette = useAppTheme();

  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: palette.background },
        headerTintColor: palette.textPrimary,
        headerShadowVisible: false,
        tabBarActiveTintColor: palette.accent,
        tabBarInactiveTintColor: palette.textTertiary,
        tabBarStyle: {
          backgroundColor: palette.surfaceOpaque,
          borderTopColor: palette.divider,
        },
        sceneStyle: { backgroundColor: palette.background },
      }}
      screenListeners={{
        tabPress: () => {
          Haptics.selectionAsync().catch(() => undefined);
        },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: 'Signals',
          headerTitle: 'NEWSEDGE AI',
          tabBarIcon: ({ color, size }) => (
            <SymbolView
              name="bolt.horizontal.circle.fill"
              tintColor={color}
              size={size}
            />
          ),
        }}
      />
      <Tabs.Screen
        name="news"
        options={{
          title: 'Wire',
          headerTitle: 'Breaking Wire',
          tabBarIcon: ({ color, size }) => (
            <SymbolView name="newspaper.fill" tintColor={color} size={size} />
          ),
        }}
      />
      <Tabs.Screen
        name="watchlist"
        options={{
          title: 'Watchlist',
          headerTitle: 'Watchlist',
          tabBarIcon: ({ color, size }) => (
            <SymbolView name="star.circle.fill" tintColor={color} size={size} />
          ),
        }}
      />
      <Tabs.Screen
        name="alerts"
        options={{
          title: 'Alerts',
          headerTitle: 'Push Alerts',
          tabBarIcon: ({ color, size }) => (
            <SymbolView name="bell.badge.fill" tintColor={color} size={size} />
          ),
        }}
      />
      <Tabs.Screen
        name="settings"
        options={{
          title: 'System',
          headerTitle: 'System & Health',
          tabBarIcon: ({ color, size }) => (
            <SymbolView name="slider.horizontal.3" tintColor={color} size={size} />
          ),
        }}
      />
    </Tabs>
  );
}
