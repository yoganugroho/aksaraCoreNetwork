import AreaMessages from '@/components/i18n/AreaMessages';

export default function DashboardHomeLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/(home)">{children}</AreaMessages>;
}
