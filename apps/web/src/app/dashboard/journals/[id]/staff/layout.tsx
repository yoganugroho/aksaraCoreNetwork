import AreaMessages from '@/components/i18n/AreaMessages';

export default function StaffLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/staff">{children}</AreaMessages>;
}
