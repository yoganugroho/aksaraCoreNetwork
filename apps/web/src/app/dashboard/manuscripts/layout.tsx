import AreaMessages from '@/components/i18n/AreaMessages';

export default function ManuscriptsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/manuscripts">{children}</AreaMessages>;
}
