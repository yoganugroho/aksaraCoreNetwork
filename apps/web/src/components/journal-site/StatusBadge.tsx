import { useTranslations } from 'next-intl';
import { CheckCircleIcon, PauseCircleIcon } from '@heroicons/react/24/outline';

export default function StatusBadge({ open }: { open: boolean }) {
  const t = useTranslations('site.status');
  const Icon = open ? CheckCircleIcon : PauseCircleIcon;
  return (
    <span className={`badge ${open ? 'badge-success' : 'badge-neutral'}`}>
      <Icon className="h-3.5 w-3.5" aria-hidden />
      {open ? t('open') : t('closed')}
    </span>
  );
}
