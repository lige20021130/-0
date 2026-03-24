import type { ReactElement, ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { render } from '@testing-library/react';

export function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 0,
      },
      mutations: {
        retry: false,
      },
    },
  });
}

export function renderWithProviders(
  ui: ReactElement,
  {
    route = '/',
    wrapper,
  }: {
    route?: string;
    wrapper?: (children: ReactNode) => ReactNode;
  } = {},
) {
  const queryClient = createTestQueryClient();

  const BaseWrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
    </QueryClientProvider>
  );

  if (wrapper) {
    return {
      queryClient,
      ...render(<BaseWrapper>{wrapper(ui)}</BaseWrapper>),
    };
  }

  return {
    queryClient,
    ...render(ui, { wrapper: BaseWrapper }),
  };
}
