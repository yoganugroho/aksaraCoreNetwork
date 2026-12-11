import AreaMessages from '@/components/i18n/AreaMessages';

export default function IssuesLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/issues">{children}</AreaMessages>;
}
