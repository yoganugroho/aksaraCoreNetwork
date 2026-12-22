'use client';

import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import type { UserMe } from '@/lib/api';
import { cookieLocale, cookieOutOfStep, uiLanguageCookie } from '@/i18n/locale';
import { decide } from '@/lib/site-host';

// Loaded when first used, so a journal's public pages, which never ask for
// the session, don't download the API client.
const loadAuthApi = async () => (await import('@/lib/api')).authApi;

/**
 * A journal's public site never needs the session: on the journal's own domain
 * the API wouldn't accept the request (CORS), and on /j/… it only adds a 401.
 */
function onPublicJournalSite(): boolean {
  if (typeof window === 'undefined') return false;
  const { hostname, pathname } = window.location;
  return pathname.startsWith('/j/') || decide(hostname, '/', process.env.NEXT_PUBLIC_APP_URL).kind !== 'platform';
}

interface AuthContextValue {
  user: UserMe | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserMe | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const router = useRouter();

  const refresh = useCallback(async () => {
    try {
      const { data } = await (await loadAuthApi()).me();
      setUser(data);
      // The account's interface language wins (another browser may have
      // changed it): bring the cookie the server reads in step, then re-render.
      if (cookieOutOfStep(cookieLocale(document.cookie), data.ui_language)) {
        document.cookie = uiLanguageCookie(data.ui_language ?? null);
        router.refresh();
      }
    } catch {
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, [router]);

  useEffect(() => {
    if (onPublicJournalSite()) {
      setIsLoading(false);
      return;
    }
    refresh();
    
    // Poll every 5 minutes to verify session is still valid server-side
    // This implements the BYOK maximum security posture by invalidating client state
    // if the server-side session expires or is terminated.
    const intervalId = setInterval(() => {
      refresh();
    }, 5 * 60 * 1000);
    
    return () => clearInterval(intervalId);
  }, [refresh]);

  const login = async (email: string, password: string) => {
    await (await loadAuthApi()).login({ email, password });
    await refresh();
  };

  const logout = async () => {
    await (await loadAuthApi()).logout();
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        isAuthenticated: !!user,
        login,
        logout,
        refresh,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
