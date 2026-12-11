import { useTranslations } from 'next-intl';
import Wordmark from '@/components/Wordmark';

export default function Footer() {
  const t = useTranslations('landing');
  return (
    <footer className="px-4 py-10 sm:px-6">
      <div className="mx-auto flex max-w-6xl flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Wordmark />
        <p className="text-sm text-text-muted">
          {t.rich('footer', {
            a1: (c) => <a href="https://aksara.science" className="link">{c}</a>,
            a2: (c) => <a href="https://openjr.org" className="link">{c}</a>,
          })}
        </p>
      </div>
    </footer>
  );
}
