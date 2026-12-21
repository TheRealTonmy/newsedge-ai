import React from 'react';
import { render } from '@testing-library/react-native';
import { FreshnessBadge } from '@/components/badges/FreshnessBadge';

describe('FreshnessBadge', () => {
  it('distinguishes REAL-TIME, DELAYED, and CACHED labels honestly', async () => {
    const rt = await render(<FreshnessBadge freshness="real_time" />);
    expect(rt.getByText('REAL-TIME')).toBeTruthy();

    const delayed = await render(<FreshnessBadge freshness="delayed" delayMinutes={15} />);
    expect(delayed.getByText('DELAYED 15m')).toBeTruthy();

    const cached = await render(
      <FreshnessBadge freshness="cached" servedFromCache cacheAgeSeconds={12} />
    );
    expect(cached.getByText('CACHED 12s')).toBeTruthy();
  });

  it('hides freshness badge for synthetic test fixtures', async () => {
    const syn = await render(<FreshnessBadge freshness="synthetic" />);
    expect(syn.queryByText(/REAL-TIME|DELAYED|CACHED/)).toBeNull();
  });
});
