import AreaMessages from '@/components/i18n/AreaMessages';

export default function DomainFrameworksLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/domain-frameworks">{children}</AreaMessages>;
}
