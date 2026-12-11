import type { PublicJournal } from '@/lib/api';
import { platformHref } from './links';

export default function SiteFooter({ journal }: { journal: PublicJournal }) {
  return (
    <footer className="mt-16 border-t border-border-subtle">
      <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-6 text-xs text-text-subtle sm:flex-row sm:justify-between sm:px-8">
        <p>
          © {new Date().getFullYear()} {journal.publisher || journal.name}
        </p>
        <p>
          Powered by{' '}
          <a href={platformHref('/')} className="link">
            Aksara Core Network
          </a>
        </p>
      </div>
    </footer>
  );
}
