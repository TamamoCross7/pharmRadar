import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../App';
import { EmptyState, ErrorState, TableSkeleton } from '../components/ui/AsyncState';

function renderWithRoute(route: string) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AsyncState UI primitives', () => {
  it('renders loading, empty, and error states with retry callback', () => {
    const onRetry = vi.fn();
    render(
      <div>
        <TableSkeleton rows={2} cols={2} />
        <EmptyState title="暂无记录" />
        <ErrorState message="网络超时" onRetry={onRetry} />
      </div>,
    );

    expect(screen.getByRole('status', { name: '正在加载数据' })).toBeInTheDocument();
    expect(screen.getByText('暂无记录')).toBeInTheDocument();
    expect(screen.getByText('网络超时')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重新加载' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe('Workbench routing', () => {
  it('renders dashboard overview route and navigation links', async () => {
    const overviewPayload = {
      counts: {
        drug_count: 10,
        target_count: 4,
        trial_count: 20,
        event_count: 3,
        approval_count: 2,
        evidence_count: 15,
        result_count: 5,
        pending_review_count: 1,
      },
      phase_dist: [],
      modality_dist: [],
      top_targets: [],
      event_type_dist: [],
      recent_events: [],
      source_health: [],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (input: string | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/dashboard/overview')) {
          return { ok: true, json: async () => overviewPayload };
        }
        return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
      }),
    );

    renderWithRoute('/');
    expect(screen.getByRole('heading', { name: '全球抗癌药研发态势概览' })).toBeInTheDocument();
    expect(await screen.findByText('核心信源健康度')).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it('renders evidence page wired to live endpoints', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (input: string | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/evidence/clinical-results')) {
          return { ok: true, json: async () => ({ items: [] }) };
        }
        if (url.includes('/api/v1/evidence')) {
          return { ok: true, json: async () => ({ total: 0, items: [] }) };
        }
        return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
      }),
    );

    renderWithRoute('/evidence');
    expect(screen.getByRole('heading', { name: '医学证据研判与结构化终点' })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
