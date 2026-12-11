import { useFormatter, useTranslations } from 'next-intl';
import { paypalHref, type ApcSettings } from '@/lib/apc';

/** What the journal charges authors and how to pay it. Nothing when not set. */
export default function ApcSection({ apc }: { apc: ApcSettings | null }) {
  const t = useTranslations('site.apc');
  const format = useFormatter();
  if (!apc) return null;
  const price = (amount: number, currency: string) =>
    format.number(amount, { style: 'currency', currency, maximumFractionDigits: Number.isInteger(amount) ? 0 : 2 });
  const prices = [
    apc.local_amount !== null && apc.local_currency
      ? { label: t('local'), text: price(apc.local_amount, apc.local_currency) }
      : null,
    apc.intl_amount !== null ? { label: t('international'), text: price(apc.intl_amount, apc.intl_currency) } : null,
  ].filter((p): p is { label: string; text: string } => p !== null);
  const paypalLink = apc.paypal ? paypalHref(apc.paypal) : null;
  return (
    <section aria-labelledby="apc" className="py-8">
      <h2 id="apc" className="font-serif text-2xl font-semibold text-text">{t('title')}</h2>
      {prices.length > 0 && (
        <dl className="mt-4 grid gap-3 sm:grid-cols-2">
          {prices.map((p) => (
            <div key={p.label} className="rounded-md border border-border-subtle bg-surface p-4">
              <dt className="text-sm text-text-muted">{p.label}</dt>
              <dd className="mt-1 text-xl font-semibold text-text">{p.text}</dd>
            </div>
          ))}
        </dl>
      )}
      {apc.bank_accounts.length > 0 && (
        <div className="mt-6 grid gap-4 sm:grid-cols-2">
          {apc.bank_accounts.map((a, i) => (
            <div key={i} className="rounded-md border border-border-subtle p-4 text-sm">
              <h3 className="font-semibold text-text">{a.label ?? t('bankTransfer')}</h3>
              <dl className="mt-2 space-y-1">
                <div className="flex gap-2"><dt className="text-text-muted">{t('bank')}</dt><dd>{a.bank_name}</dd></div>
                <div className="flex gap-2"><dt className="text-text-muted">{t('holder')}</dt><dd>{a.account_holder}</dd></div>
                <div className="flex gap-2"><dt className="text-text-muted">{t('number')}</dt><dd className="font-mono">{a.account_number}</dd></div>
                <div className="flex gap-2"><dt className="text-text-muted">{t('currency')}</dt><dd>{a.currency}</dd></div>
                {a.swift_bic && (
                  <div className="flex gap-2"><dt className="text-text-muted">{t('swift')}</dt><dd className="font-mono">{a.swift_bic}</dd></div>
                )}
              </dl>
            </div>
          ))}
        </div>
      )}
      {apc.paypal && (
        <p className="mt-6 text-sm text-text">
          <span className="text-text-muted">{t('paypal')} </span>
          {paypalLink ? (
            <a href={paypalLink} target="_blank" rel="noopener noreferrer" className="link">{apc.paypal}</a>
          ) : (
            <span className="font-mono">{apc.paypal}</span>
          )}
        </p>
      )}
      {apc.note && <p className="mt-4 max-w-prose whitespace-pre-wrap text-base leading-relaxed text-text">{apc.note}</p>}
    </section>
  );
}
