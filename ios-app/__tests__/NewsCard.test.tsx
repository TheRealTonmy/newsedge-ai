import React from 'react';
import { Linking } from 'react-native';
import { fireEvent, render } from '@testing-library/react-native';
import { NewsCard } from '@/components/cards/NewsCard';
import { NewsArticle } from '@/types/api';

const mockPush = jest.fn();

jest.mock('expo-router', () => ({
  useRouter: () => ({
    push: mockPush,
  }),
}));

const baseArticle: NewsArticle = {
  id: 'art-1',
  provider: 'sec_edgar',
  external_id: 'sec-8k-100',
  url: 'https://www.sec.gov/Archives/edgar/data/1045810/000104581026000010-index.htm',
  headline: 'SEC Form 8-K: NVIDIA Reports Record Data Center Revenue',
  teaser: 'Item 2.02 results of operations.',
  author: 'SEC Filing Desk',
  source_name: 'SEC EDGAR',
  source_credibility_tier: 1,
  source_credibility_score: 0.98,
  published_at: new Date(Date.now() - 120_000).toISOString(),
  ingested_at: new Date().toISOString(),
  news_freshness: 'live',
  ingestion_lag_seconds: 20,
  story_cluster_id: 'cluster-1',
  cluster_article_count: 1,
  novelty_score: 0.98,
  is_recap: false,
  is_synthetic: false,
  data_source_label: null,
  tickers: [
    {
      symbol: 'NVDA',
      role: 'primary',
      confidence: 0.98,
      extraction_method: 'provider_tag',
    },
  ],
};

describe('NewsCard', () => {
  beforeEach(() => {
    mockPush.mockClear();
  });

  it('renders LIVE WIRE badge, timestamp, author attribution, tappable ticker, and Source link', async () => {
    const openSpy = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
    const { getByText } = await render(<NewsCard article={baseArticle} />);

    expect(getByText('LIVE WIRE')).toBeTruthy();
    expect(getByText(/T1 • SEC EDGAR • SEC Filing Desk/)).toBeTruthy();
    expect(getByText(/UTC/)).toBeTruthy();

    await fireEvent.press(getByText('$NVDA'));
    expect(mockPush).toHaveBeenCalledWith('/ticker/NVDA');

    await fireEvent.press(getByText('Source ↗'));
    expect(openSpy).toHaveBeenCalledWith(baseArticle.url);
    openSpy.mockRestore();
  });

  it('renders DELAYED RSS badge for delayed RSS articles', async () => {
    const delayedRss: NewsArticle = {
      ...baseArticle,
      id: 'art-2',
      provider: 'financial_rss',
      source_name: 'MarketWatch',
      source_credibility_tier: 2,
      author: null,
      news_freshness: 'delayed',
      ingestion_lag_seconds: 420,
    };
    const { getByText } = await render(<NewsCard article={delayedRss} />);
    expect(getByText('DELAYED RSS')).toBeTruthy();
  });

  it('renders SYNTHETIC badge and hides Source link for synthetic invalid URLs', async () => {
    const syntheticArt: NewsArticle = {
      ...baseArticle,
      id: 'art-3',
      provider: 'synthetic_fixture',
      url: 'https://example.invalid/synthetic/nvda',
      is_synthetic: true,
      data_source_label: '[SYNTHETIC TEST DATA]',
      news_freshness: 'synthetic',
    };
    const { getByText, queryByText } = await render(<NewsCard article={syntheticArt} />);
    expect(getByText('SYNTHETIC')).toBeTruthy();
    expect(queryByText('Source ↗')).toBeNull();
  });
});
