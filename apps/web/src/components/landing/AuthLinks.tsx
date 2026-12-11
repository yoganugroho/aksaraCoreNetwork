'use client';

/** The landing page's links that depend on being signed in; the labels come translated from the server. */
import Link from 'next/link';
import { useAuth } from '@/contexts/AuthContext';

export function SubmitLink({ label }: { label: string }) {
  const { isAuthenticated } = useAuth();
  return (
    <Link href={isAuthenticated ? '/dashboard/submit' : '/register'} className="btn-primary px-5 py-2.5">
      {label}
    </Link>
  );
}

export function NavActions({ dashboard, signIn, getStarted }: { dashboard: string; signIn: string; getStarted: string }) {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? (
    <Link href="/dashboard" className="btn-primary">{dashboard}</Link>
  ) : (
    <>
      <Link href="/login" className="btn-ghost">{signIn}</Link>
      <Link href="/register" className="btn-primary">{getStarted}</Link>
    </>
  );
}
