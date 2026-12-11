import AreaMessages from '@/components/i18n/AreaMessages';

export default function ProductionQueueLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/production">{children}</AreaMessages>;
}
