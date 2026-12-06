import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import AgentObservationsPage from './page';

it('offers each observation period while the default window loads', () => {
  const html = renderToStaticMarkup(createElement(AgentObservationsPage));

  expect(html).toContain('24 saat</button>');
  expect(html).toContain('7 gün</button>');
  expect(html).toContain('30 gün</button>');
});
