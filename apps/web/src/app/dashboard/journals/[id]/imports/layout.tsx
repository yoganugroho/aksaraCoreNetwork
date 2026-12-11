import AreaMessages from '@/components/i18n/AreaMessages';

export default function ImportsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/imports">{children}</AreaMessages>;
}
