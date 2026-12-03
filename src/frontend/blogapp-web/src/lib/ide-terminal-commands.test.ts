import { describe, expect, it } from 'vitest';
import {
  completeTerminalInput,
  filterSlugsByPrefix,
  parseTerminalCommand,
} from './ide-terminal-commands';

describe('parseTerminalCommand', () => {
  it('grep ve grep -r terimini ayıklar', () => {
    expect(parseTerminalCommand('grep docker')).toMatchObject({
      kind: 'grep',
      value: 'docker',
    });
    expect(parseTerminalCommand('grep -r "signalr hub"')).toMatchObject({
      kind: 'grep',
      value: 'signalr hub',
    });
  });

  it('cat slugunu .md uzantısız döner', () => {
    expect(parseTerminalCommand('cat vim-shortcuts.md')).toMatchObject({
      kind: 'cat',
      value: 'vim-shortcuts',
    });
  });

  it('ask gibi agent komutlarını unknown yapar', () => {
    expect(parseTerminalCommand('ask nedir bu?').kind).toBe('unknown');
  });
});

describe('completeTerminalInput', () => {
  it('komut adını tamamlar', () => {
    expect(completeTerminalInput('wh')).toBe('whoami');
    expect(completeTerminalInput('gr')).toBe('grep');
  });

  it('cat için slug tamamlar', () => {
    expect(completeTerminalInput('cat vim', ['vim-shortcuts', 'docker-tips'])).toBe(
      'cat vim-shortcuts',
    );
    expect(completeTerminalInput('cat', ['ide-outline-demo', 'docker-tips'])).toBe(
      'cat ide-outline-demo',
    );
  });
});

describe('filterSlugsByPrefix', () => {
  it('önek ile filtreler', () => {
    expect(filterSlugsByPrefix(['alpha', 'alpine', 'beta'], 'al')).toEqual(['alpha', 'alpine']);
  });
});
