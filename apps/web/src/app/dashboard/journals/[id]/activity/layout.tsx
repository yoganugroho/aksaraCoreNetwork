import AreaMessages from '@/components/i18n/AreaMessages';

export default function ActivityLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/activity">{children}</AreaMessages>;
}
