import AreaMessages from '@/components/i18n/AreaMessages';

export default function QueueLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/queue">{children}</AreaMessages>;
}
