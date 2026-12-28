'use client';

import { useEffect, useState } from 'react';
import { useTranslations } from 'next-intl';

import { apiErrorMessage, mailSettingsApi, type MailSettings, type MailSettingsInput } from '@/lib/api';
import { fieldErrors } from '@/lib/journal-settings';

// The API accepts only these
const PORTS = [465, 587, 25, 2465, 2525, 2587];
const SECURITY = ['ssl', 'starttls', 'none'] as const;

// The password is never sent to the browser, so it always starts blank
function toDraft(s: MailSettings): MailSettingsInput {
  const { host, port, security, username, mail_from, mail_from_name } = s;
  return { host, port, security, username, mail_from, mail_from_name, password: '' };
}

/** SUPER_ADMIN: the mail server, saved in the app instead of the server's environment. */
export default function MailSettingsForm() {
  const t = useTranslations('testEmail.form');
  const [saved, setSaved] = useState<MailSettings | null>(null);
  const [draft, setDraft] = useState<MailSettingsInput | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    mailSettingsApi
      .get()
      .then(({ data }) => {
        setSaved(data);
        setDraft(toDraft(data));
      })
      .catch((err) => setMessage({ ok: false, text: apiErrorMessage(err, t('loadFailed')) }));
  }, [t]);

  const result = (
    <div aria-live="polite" className="text-sm">
      {message && <p className={message.ok ? 'text-success' : 'text-danger'}>{message.text}</p>}
    </div>
  );
  if (!saved || !draft) return result;

  // The API keeps a stored password only for the server and username it was saved with
  const keepsPassword =
    saved.source === 'SETTINGS' &&
    saved.password_set &&
    draft.host === saved.host &&
    draft.username === saved.username;

  const set = (patch: Partial<MailSettingsInput>) => {
    setDraft({ ...draft, ...patch });
    setMessage(null);
  };

  const run = async (action: () => Promise<{ data: MailSettings }>, done: string) => {
    setBusy(true);
    setErrors({});
    setMessage(null);
    try {
      const { data } = await action();
      setSaved(data);
      setDraft(toDraft(data));
      setMessage({ ok: true, text: done });
    } catch (err) {
      const byField = fieldErrors(err);
      setErrors(byField);
      setMessage({ ok: false, text: Object.values(byField)[0] ?? apiErrorMessage(err, t('saveFailed')) });
    } finally {
      setBusy(false);
    }
  };

  const describe = (id: string, help?: string) => ({
    'aria-invalid': errors[id] ? true : undefined,
    'aria-describedby':
      [help && `mail-${id}-help`, errors[id] && `mail-${id}-error`].filter(Boolean).join(' ') || undefined,
  });
  const notes = (id: string, help?: string) => (
    <>
      {help && <p id={`mail-${id}-help`} className="mt-1 text-xs text-text-subtle">{help}</p>}
      {errors[id] && <p id={`mail-${id}-error`} className="mt-1 text-xs text-danger">{errors[id]}</p>}
    </>
  );
  const field = (
    id: 'host' | 'username' | 'password' | 'mail_from' | 'mail_from_name',
    label: string,
    props: React.InputHTMLAttributes<HTMLInputElement> = {},
    help?: string,
  ) => (
    <div>
      <label htmlFor={`mail-${id}`} className="label-base">{label}</label>
      <input
        id={`mail-${id}`}
        className="input-base w-full"
        value={draft[id]}
        onChange={(e) => set({ [id]: e.target.value })}
        {...describe(id, help)}
        {...props}
      />
      {notes(id, help)}
    </div>
  );

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        run(() => mailSettingsApi.save(draft), t('saved'));
      }}
      className="space-y-4"
    >
      <p className="text-sm text-text-muted">{saved.locked ? t('locked') : t(`source.${saved.source}`)}</p>
      <fieldset disabled={saved.locked || busy} className="space-y-4">
        {field('host', t('host'), { required: true, placeholder: 'smtp.example.org', autoComplete: 'off' })}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="mail-security" className="label-base">{t('security')}</label>
            <select
              id="mail-security"
              className="input-base w-full"
              value={draft.security}
              onChange={(e) => set({ security: e.target.value as MailSettings['security'] })}
              {...describe('security')}
            >
              {SECURITY.map((s) => <option key={s} value={s}>{t(`securityOption.${s}`)}</option>)}
            </select>
            {notes('security')}
          </div>
          <div>
            <label htmlFor="mail-port" className="label-base">{t('port')}</label>
            <select
              id="mail-port"
              className="input-base w-full"
              value={draft.port}
              onChange={(e) => set({ port: Number(e.target.value) })}
              {...describe('port')}
            >
              {/* An environment value may use another port */}
              {(PORTS.includes(draft.port) ? PORTS : [draft.port, ...PORTS]).map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            {notes('port')}
          </div>
        </div>
        {field('username', t('username'), { autoComplete: 'off' })}
        {field(
          'password',
          t('password'),
          { type: 'password', autoComplete: 'new-password', required: draft.username !== '' && !keepsPassword },
          keepsPassword ? t('passwordKept') : t('passwordHelp'),
        )}
        {field('mail_from', t('mailFrom'), { type: 'email', required: true })}
        {field('mail_from_name', t('mailFromName'), { required: true, maxLength: 200 }, t('mailFromNameHelp'))}
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="btn-primary">{busy ? t('saving') : t('save')}</button>
          {saved.source === 'SETTINGS' && (
            <button type="button" className="btn-ghost" onClick={() => run(() => mailSettingsApi.reset(), t('resetDone'))}>
              {t('reset')}
            </button>
          )}
        </div>
      </fieldset>
      {result}
    </form>
  );
}
