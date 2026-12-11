'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { authApi } from '@/lib/api';
import AuthShell from '@/components/AuthShell';

export default function RegisterPage() {
  const router = useRouter();
  const t = useTranslations('auth');
  const [form, setForm] = useState({
    full_name: '',
    email: '',
    affiliation: '',
    password: '',
    confirm_password: '',
  });
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    if (form.password !== form.confirm_password) {
      setError(t('register.mismatch'));
      return;
    }
    if (form.password.length < 8) {
      setError(t('register.tooShort'));
      return;
    }

    setIsLoading(true);
    try {
      await authApi.register({
        full_name: form.full_name,
        email: form.email,
        affiliation: form.affiliation || undefined,
        password: form.password,
      });
      router.push('/login?registered=1');
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: { detail?: string } | string } } })
        ?.response?.data?.detail;
      if (typeof detail === 'object' && detail?.detail) {
        setError(detail.detail);
      } else if (typeof detail === 'string') {
        setError(detail);
      } else {
        setError(t('register.failed'));
      }
    } finally {
      setIsLoading(false);
    }
  };

  const fields = [
    { name: 'full_name', label: t('register.fullName'), type: 'text', placeholder: t('register.fullNamePlaceholder'), autoComplete: 'name' },
    { name: 'email', label: t('email'), type: 'email', placeholder: t('emailPlaceholder'), autoComplete: 'email' },
    { name: 'affiliation', label: t('register.affiliation'), type: 'text', placeholder: t('register.affiliationPlaceholder'), autoComplete: 'organization' },
    { name: 'password', label: t('password'), type: 'password', placeholder: '', autoComplete: 'new-password' },
    { name: 'confirm_password', label: t('register.confirmPassword'), type: 'password', placeholder: '', autoComplete: 'new-password' },
  ];

  return (
    <AuthShell title={t('register.title')} subtitle={t('register.subtitle')}>
      <form onSubmit={handleSubmit} id="register-form" className="space-y-4">
        {fields.map((f) => (
          <div key={f.name}>
            <label htmlFor={f.name} className="label-base">{f.label}</label>
            <input
              id={f.name}
              name={f.name}
              type={f.type}
              value={form[f.name as keyof typeof form]}
              onChange={handleChange}
              required={f.name !== 'affiliation'}
              autoComplete={f.autoComplete}
              placeholder={f.placeholder}
              className="input-base"
            />
            {f.name === 'password' && (
              <p className="mt-1.5 text-xs text-text-muted">{t('register.passwordHint')}</p>
            )}
          </div>
        ))}

        {error && (
          <div role="alert" className="notice notice-danger">{error}</div>
        )}

        <button id="register-submit" type="submit" disabled={isLoading} className="btn-primary w-full">
          {isLoading ? t('register.submitting') : t('register.submit')}
        </button>
      </form>

      <p className="mt-6 text-sm text-text-muted">
        {t.rich('register.haveAccount', { link: (chunks) => <Link href="/login" className="link">{chunks}</Link> })}
      </p>
      <p className="mt-3 text-xs text-text-muted">
        {t('register.terms')}
      </p>
    </AuthShell>
  );
}
