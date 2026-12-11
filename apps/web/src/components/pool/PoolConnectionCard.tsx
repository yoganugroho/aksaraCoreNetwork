'use client';

import { useEffect, useState } from 'react';
import { useFormatter, useTranslations } from 'next-intl';
import { useConfirm } from '@/components/ConfirmDialog';

import { API_URL, apiErrorMessage } from '@/lib/api';
import {
  arnMessage,
  credentialsProblem,
  poolIsOff,
  webhookUrl,
  type PoolConnection,
  type PoolTest,
} from '@/lib/pool';
import { poolApi } from '@/lib/pool-api';

/**
 * The journal manager's connection to the reviewer pool (tasks/pool-connector
 * PC9): paste the key and webhook secret from the journal's ARN account,
 * test it, replace it, or disconnect. Hidden while the pool is off.
 */
export default function PoolConnectionCard({ journalId }: { journalId: string }) {
  const t = useTranslations('pool.journal');
  const confirm = useConfirm();
  const format = useFormatter();
  const [state, setState] = useState<'loading' | 'off' | 'ready'>('loading');
  const [connection, setConnection] = useState<PoolConnection | null>(null);
  const [editing, setEditing] = useState(false);
  const [key, setKey] = useState('');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  const [tested, setTested] = useState<PoolTest | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    poolApi
      .connection(journalId)
      .then(({ data }) => {
        setConnection(data);
        setState('ready');
      })
      .catch((err) => {
        if (poolIsOff(err)) setState('off');
        else {
          setError(apiErrorMessage(err, t('loadFailed')));
          setState('ready');
        }
      });
  }, [journalId, t]);

  if (state !== 'ready') return null;

  const run = async (action: () => Promise<void>, fallback: string) => {
    setBusy(true);
    setError('');
    setTested(null);
    try {
      await action();
    } catch (err) {
      setError(arnMessage(err) ?? apiErrorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  };

  const connect = (e: React.FormEvent) => {
    e.preventDefault();
    const problem = credentialsProblem(key, secret);
    if (problem) {
      setError(t(problem));
      return;
    }
    run(async () => {
      setConnection((await poolApi.connect(journalId, key.trim(), secret.trim())).data);
      setKey('');
      setSecret('');
      setEditing(false);
    }, t('connectFailed'));
  };

  const test = () =>
    run(async () => {
      setTested((await poolApi.test(journalId)).data);
      setConnection((await poolApi.connection(journalId)).data);
    }, t('testFailed'));

  const disconnect = async () => {
    if (!(await confirm({ title: t('confirmDisconnect'), danger: true }))) return;
    run(async () => {
      await poolApi.disconnect(journalId);
      setConnection({ connected: false, key_last4: null, last_success_at: null, connected_at: null });
    }, t('disconnectFailed'));
  };

  const connected = connection?.connected ?? false;
  const showForm = !connected || editing;

  return (
    <section className="card p-6 mb-6 space-y-4" aria-labelledby="pool-title">
      <div>
        <h2 id="pool-title" className="font-semibold text-text mb-1">{t('title')}</h2>
        <p className="text-sm text-text-muted">{t('intro')}</p>
      </div>

      {connected && connection && (
        <dl className="text-sm space-y-1">
          <div className="flex gap-2">
            <dt className="text-text-muted">{t('status')}</dt>
            <dd className="text-success">{t('connected')}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="text-text-muted">{t('key')}</dt>
            <dd className="font-mono">••••{connection.key_last4}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="text-text-muted">{t('lastSuccess')}</dt>
            <dd>
              {connection.last_success_at
                ? format.dateTime(new Date(connection.last_success_at), { dateStyle: 'medium', timeStyle: 'short' })
                : t('never')}
            </dd>
          </div>
        </dl>
      )}
      {!connected && <p className="text-sm text-text">{t('notConnected')}</p>}

      <div className="text-sm">
        <p className="text-text-muted">{t('webhook')}</p>
        <code className="font-mono text-xs break-all">{webhookUrl(API_URL, journalId)}</code>
      </div>

      {showForm && (
        <form onSubmit={connect} className="space-y-3">
          <div>
            <label htmlFor="pool-key" className="block text-sm font-medium text-text mb-1">{t('keyLabel')}</label>
            <input id="pool-key" type="password" autoComplete="off" className="input-base w-full font-mono"
              placeholder="arnk_…" value={key} onChange={(e) => setKey(e.target.value)} />
          </div>
          <div>
            <label htmlFor="pool-secret" className="block text-sm font-medium text-text mb-1">{t('secretLabel')}</label>
            <input id="pool-secret" type="password" autoComplete="off" className="input-base w-full font-mono"
              placeholder="whsec_…" value={secret} onChange={(e) => setSecret(e.target.value)} />
            <p className="text-xs text-text-subtle mt-1">{t('pasteHint')}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className="btn-primary">
              {busy ? t('saving') : connected ? t('saveNewKey') : t('connect')}
            </button>
            {editing && (
              <button type="button" disabled={busy} className="btn-ghost" onClick={() => setEditing(false)}>
                {t('cancel')}
              </button>
            )}
          </div>
        </form>
      )}

      {connected && !editing && (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} className="btn-secondary" onClick={test}>
            {busy ? t('testing') : t('test')}
          </button>
          <button type="button" disabled={busy} className="btn-secondary" onClick={() => setEditing(true)}>
            {t('rotate')}
          </button>
          <button type="button" disabled={busy} className="btn-danger" onClick={disconnect}>
            {t('disconnect')}
          </button>
        </div>
      )}

      <div aria-live="polite" className="text-sm">
        {tested && (
          <p className="text-success">
            {t('testOk', { name: tested.journal_name ?? '—', country: tested.journal_country ?? '—' })}
          </p>
        )}
        {error && <p role="alert" className="text-danger">{error}</p>}
      </div>
    </section>
  );
}
