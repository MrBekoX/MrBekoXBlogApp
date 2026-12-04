import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { agentApi } from './agent-api';
import { apiClient, authApi, invalidateCsrfToken } from './api';
import { useAuthStore } from '@/stores/auth-store';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function signIn(id: string) {
  useAuthStore.setState({ user: { id, userName: id, role: 'Author',
    fullName: 'Fixture account', email: 'fixture@example.invalid' }, authStatus: 'authenticated' });
}

function response(config: InternalAxiosRequestConfig, status: number, data: unknown) {
  return { config, status, data, headers: {}, statusText: String(status) };
}

function reject(config: InternalAxiosRequestConfig, status: number, message: string) {
  return new AxiosError(message, undefined, config, undefined, response(config, status, { message }));
}

function submit() {
  return agentApi.sendMessage({ question: 'Fixture question', language: 'en', modePreference: 'auto',
    budgetProfile: 'standard', conversationTopic: 'auto', idempotencyKey: 'fixture-operation' });
}

describe('agent mutation retry ownership', () => {
  const originalAdapter = apiClient.defaults.adapter;
  const token = { data: { data: { token: 'fixture-csrf' } }, headers: {} };

  beforeEach(() => { signIn('first-user'); vi.spyOn(axios, 'get').mockResolvedValue(token); });
  afterEach(() => {
    useAuthStore.setState({ user: null, authStatus: 'idle' });
    apiClient.defaults.adapter = originalAdapter;
    invalidateCsrfToken();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each([
    ['submit after account change', submit, true],
    ['cancel after account change', () => agentApi.cancelRun('fixture-run'), true],
    ['resume after account change', () => agentApi.resumeRun('fixture-run', { expectedInputVersion: 2 }), true],
    ['submit after same-owner refresh', submit, false],
  ] as const)('guards the authorization retry for %s', async (_action, post, changeOwner) => {
    const refreshStarted = deferred<void>();
    const refresh = deferred<{ success: boolean }>();
    vi.spyOn(authApi, 'refreshToken').mockImplementation(() => {
      refreshStarted.resolve();
      return refresh.promise;
    });
    const send = vi.fn(async (config: InternalAxiosRequestConfig) => response(config, 202,
      { success: true, data: { runId: 'fixture-run' } }));
    send.mockImplementationOnce(async (config) => { throw reject(config, 401, 'Expired fixture session'); });
    apiClient.defaults.adapter = send;

    const result = post().catch((error: unknown) => error);
    await refreshStarted.promise;
    signIn(changeOwner ? 'second-user' : 'first-user');
    refresh.resolve({ success: true });

    if (changeOwner) {
      expect(send).toHaveBeenCalledOnce();
      expect(axios.isCancel(await result)).toBe(true);
    } else {
      expect(await result).toEqual({ runId: 'fixture-run' });
      expect(send).toHaveBeenCalledTimes(2);
    }
  });

  it('does not redirect the current account after the stale request refresh fails', async () => {
    const refreshStarted = deferred<void>();
    const refresh = deferred<{ success: boolean }>();
    vi.spyOn(authApi, 'refreshToken').mockImplementation(() => {
      refreshStarted.resolve();
      return refresh.promise;
    });
    const replace = vi.fn();
    vi.stubGlobal('window', { location: { replace } });
    apiClient.defaults.adapter = async (config) => { throw reject(config, 401, 'Expired fixture session'); };

    const result = submit().catch((error: unknown) => error);
    await refreshStarted.promise;
    signIn('second-user');
    refresh.resolve({ success: false });

    expect(replace).not.toHaveBeenCalled();
    expect(axios.isCancel(await result)).toBe(true);
  });

  it.each([false, true])('guards the CSRF retry when the account changes (%s)', async (changeOwner) => {
    const tokenRefreshStarted = deferred<void>();
    const tokenRefresh = deferred<typeof token>();
    vi.mocked(axios.get).mockResolvedValueOnce(token).mockImplementationOnce(() => {
      tokenRefreshStarted.resolve();
      return tokenRefresh.promise;
    });
    const send = vi.fn(async (config: InternalAxiosRequestConfig) => response(config, 202,
      { success: true, data: { runId: 'fixture-run' } }));
    send.mockImplementationOnce(async (config) => { throw reject(config, 400, 'Expired fixture CSRF token'); });
    apiClient.defaults.adapter = send;

    const result = submit().catch((error: unknown) => error);
    await tokenRefreshStarted.promise;
    if (changeOwner) signIn('second-user');
    tokenRefresh.resolve(token);

    if (changeOwner) {
      expect(send).toHaveBeenCalledOnce();
      expect(axios.isCancel(await result)).toBe(true);
    } else {
      expect(await result).toEqual({ runId: 'fixture-run' });
      expect(send).toHaveBeenCalledTimes(2);
    }
  });
});
